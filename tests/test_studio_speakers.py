from types import SimpleNamespace

import numpy as np
from pytest import approx

from app.services import studio_speakers as speakers

RATE = speakers.RATE


def test_overlapping_turns_get_exact_sample_boundaries():
    turns = [SimpleNamespace(speaker=0, start=0.1, end=3.0),
             SimpleNamespace(speaker=1, start=2.0, end=4.0)]
    assert speakers._ranges(turns, 5 * RATE) == [
        (0, 1600, []), (1600, 2 * RATE, [0]), (2 * RATE, 3 * RATE, [0, 1]),
        (3 * RATE, 4 * RATE, [1]), (4 * RATE, 5 * RATE, []),
    ]


def _source_pair(length):
    time = np.arange(length) / RATE
    return np.stack((0.002 * np.cos(2 * np.pi * 220 * time),
                     -0.003 * np.cos(2 * np.pi * 330 * time))).astype(np.float32)


def test_separator_reorders_stems_and_refuses_ambiguous_or_excessive_overlap():
    sources = _source_pair(3 * RATE)

    class Models:
        def separate(self, chunk):
            return sources[::-1] * 100

        def embed(self, candidate, *, minimum_seconds):
            return np.array([1, 0]) if candidate[0] > 0 else np.array([0, 1])

    audio = sources.sum(0)
    anchors = {0: np.array([1, 0]), 1: np.array([0, 1])}
    split, evidence = speakers._decode_overlap(audio, [0, 1], anchors, Models())
    assert evidence["status"] == "estimated-separation"
    assert split.shape == (2, len(audio))
    np.testing.assert_allclose(split, sources, atol=1e-8)
    assert evidence["windows"][0]["stem_gains"] == approx([0.01, 0.01])

    anchors[1] = anchors[0]
    split, evidence = speakers._decode_overlap(audio, [0, 1], anchors, Models())
    assert split is None and evidence["reason"] == "ambiguous-speaker-attribution"
    split, evidence = speakers._decode_overlap(audio, [0, 1, 2], anchors, Models())
    assert split is None and evidence["reason"] == "more-than-two-overlapping-speakers"


def test_short_overlap_uses_pair_context_and_returns_only_original_interval():
    sources = _source_pair(4 * RATE)

    class Models:
        def separate(self, chunk):
            self.seen = chunk
            return sources[:, RATE:3 * RATE] * 50

        def embed(self, candidate, *, minimum_seconds):
            assert len(candidate) >= RATE * minimum_seconds
            return np.array([1, 0]) if candidate[0] > 0 else np.array([0, 1])

    audio = sources.sum(0)
    ranges = [(0, RATE, [2]), (RATE, 2 * RATE, [0]), (2 * RATE, 5 * RATE // 2, [0, 1]),
              (5 * RATE // 2, 3 * RATE, [1]), (3 * RATE, 4 * RATE, [2])]
    context, core = speakers._overlap_context(audio, ranges, 2)
    assert core == (RATE, 3 * RATE // 2)
    np.testing.assert_array_equal(context, audio[RATE:3 * RATE])
    models = Models()
    anchors = {0: np.array([1, 0]), 1: np.array([0, 1])}
    stems, evidence = speakers._decode_overlap(context, [0, 1], anchors, models, core=core)
    assert evidence["status"] == "estimated-separation"
    assert evidence["windows"][0]["relative_start_frame"] == -RATE
    assert evidence["windows"][0]["relative_end_frame"] == RATE
    assert evidence["windows"][0]["input_gain"] > 1
    assert len(models.seen) == 2 * RATE
    np.testing.assert_allclose(stems, sources[:, 2 * RATE:5 * RATE // 2], atol=1e-8)

    stems, decision = speakers._decode_overlap(context, [0, 1], anchors, models, core=(RATE, RATE + 20))
    assert stems is None and decision["reason"] == "overlap-below-minimum-duration"

    stems, decision = speakers._decode_overlap(-context, [0, 1], anchors, models, core=core)
    assert stems is None and decision["reason"] == "inconsistent-separated-levels"


def test_overlap_window_evidence_can_be_serialized_for_the_signed_audit():
    class Models:
        def separate(self, chunk):
            return np.stack((chunk, -chunk))

        def embed(self, candidate, *, minimum_seconds):
            return np.array([1.0, 0.0])

    audio = _source_pair(16 * RATE).sum(0)
    anchors = {0: np.array([1.0, 0.0]), 1: np.array([0.0, 1.0])}
    _, evidence = speakers._decode_overlap(audio, [0, 1], anchors, Models(), core=(7 * RATE, 8 * RATE))
    assert evidence["windows"][0]["relative_start_frame"] < 0
    assert evidence["windows"][0]["relative_end_frame"] > RATE
    speakers.identity.canonical(evidence)


def test_screening_excludes_overlaps_and_italian_from_model(monkeypatch):
    def unexpected(*a, **k):
        raise AssertionError("Ineligible samples reached F18.")

    monkeypatch.setattr(speakers.speech_screening, "screen_samples", unexpected)
    audio = np.zeros(6 * speakers.studio.RATE)
    assert speakers._screen_segment(audio, [0], "it", True, None, None) == {
        "status": "indeterminate", "reason": "language-outside-pilot"}
    assert speakers._screen_segment(audio, [0, 1], "en", True, None, None) == {
        "status": "indeterminate", "reason": "overlapping-speakers"}


def test_cross_file_candidate_excludes_enrolled_source_and_close_ties():
    model = speakers.MODELS["embedding"][1]
    profiles = {"a": {"source_sha256": "source-a", "model_sha256": model, "embedding": [1.0, 0.0]}}
    assert speakers._suggest(np.array([1.0, 0.0]), profiles, "source-a") is None
    assert speakers._suggest(np.array([1.0, 0.0]), profiles, "source-b") == {
        "profile_id": "a", "similarity": 1.0, "status": "needs-review"}
    profiles["b"] = {**profiles["a"], "source_sha256": "source-c"}
    assert speakers._suggest(np.array([1.0, 0.0]), profiles, "source-b") is None


def test_automatic_labels_merge_duplicate_turns_but_keep_coactive_voices_separate():
    from app.services.studio_speaker_labels import reconcile

    class Model:
        def embed(self, samples, *, minimum_seconds):
            return {1: np.array([1., 0.]), 2: np.array([.95, .31225]),
                    3: np.array([.92, .39192])}[int(samples[0])]

    audio = np.repeat(np.array([1, 2, 3, 0]), RATE)
    turns = [(0, RATE, [1]), (RATE, 2 * RATE, [2]), (2 * RATE, 3 * RATE, [3]),
             (3 * RATE, 4 * RATE, [1, 3])]
    result, evidence = reconcile(audio, turns, Model())
    assert len({label for _, _, active in result for label in active}) == 2
    assert len(result[-1][2]) == 2
    assert {d["status"] for d in evidence["decisions"]} == {"merged", "blocked-coactivity"}


def test_voice_graph_and_transcript_link_to_source_frames():
    intervals = [{"start_frame": 2 * RATE, "end_frame": 3 * RATE, "speakers": [2],
                  "separation": {"status": "source-single-speaker"}}]
    voices = [{"speaker": 2, "audio_sha256": "solo-digest"}]
    graph = speakers._source_graph("media", "source-digest", "session", intervals, voices)
    assert graph["entities"][0] == {"id": "source:media", "kind": "media-source", "sha256": "source-digest"}
    entity = "voice:" + voices[0]["evidence_fingerprint"]
    assert any(edge["from"] == entity and edge["relation"] == "active-in" for edge in graph["relations"])
    assert len(voices[0]["evidence_fingerprint"]) == 64
    parts = speakers._transcript_utterances([{"words": [
        {"word": "Supported", "start": .4, "end": .8, "probability": .9},
        {"word": "Outside", "start": 1.1, "end": 1.5, "probability": .9},
    ]}], intervals, 2 * RATE, entity)
    assert parts[0]["text"] == "Supported"
    assert parts[0]["voice"] == entity
    assert parts[0]["start_frame"] == round(2.4 * RATE)
    assert parts[0]["words"][0]["source_intervals"] == [[2 * RATE, 3 * RATE]]
