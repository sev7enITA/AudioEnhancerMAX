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


def test_separator_reorders_stems_and_refuses_ambiguous_or_excessive_overlap():
    class Models:
        def separate(self, chunk):
            return np.stack((np.full_like(chunk, 0.8), np.full_like(chunk, 0.2)))

        def embed(self, candidate):
            return np.array([0, 1]) if candidate[0] > 0.5 else np.array([1, 0])

    audio = np.zeros(3 * RATE)
    anchors = {0: np.array([1, 0]), 1: np.array([0, 1])}
    split, evidence = speakers._decode_overlap(audio, [0, 1], anchors, Models())
    assert evidence["status"] == "estimated-separation"
    assert split.shape == (2, len(audio))
    assert split[0, 0] == approx(0.2)
    assert split[1, 0] == approx(0.8)

    anchors[1] = anchors[0]
    split, evidence = speakers._decode_overlap(audio, [0, 1], anchors, Models())
    assert split is None and evidence["reason"] == "ambiguous-speaker-attribution"
    split, evidence = speakers._decode_overlap(audio, [0, 1, 2], anchors, Models())
    assert split is None and evidence["reason"] == "more-than-two-overlapping-speakers"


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
