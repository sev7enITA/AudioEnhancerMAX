from hashlib import sha256
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.main import app
from app.services import project_studio as studio, studio_captions, transcription
from test_project_studio import complete, source_bytes


def test_caption_projection_uses_source_intervals_and_does_not_repeat_a_split_word():
    asset = {"id": "a", "sha256": "a" * 64, "duration": 3.0}
    segments = [{"start": 0.1, "end": 2.8, "text": "first second third", "words": [
        {"word": label, "start": start, "end": end}
        for label, start, end in [("first", 0.1, 0.5), ("second", 0.7, 1.3), ("third", 1.8, 2.8)]
    ]}]
    cues = studio_captions.from_transcript(asset, {"segments": segments, "language": "en"})
    tracks = [{"id": "audible", "muted": False}, {"id": "muted", "muted": True}]
    clips = [
        {"id": "left", "asset_id": "a", "track_id": "audible", "in_point": 0.6, "out_point": 1.0, "start": 0.0},
        {"id": "right", "asset_id": "a", "track_id": "audible", "in_point": 1.0, "out_point": 2.9, "start": 0.4},
        {"id": "duplicate", "asset_id": "a", "track_id": "audible", "in_point": 1.5, "out_point": 3.0, "start": 3.0},
        {"id": "hidden", "asset_id": "a", "track_id": "muted", "in_point": 0.0, "out_point": 3.0, "start": 0.0},
    ]
    projected = studio_captions.project_captions({"captions": cues, "tracks": tracks, "clips": clips})
    assert [(cue["clip_id"], cue["text"]) for cue in projected] == [("right", "second third"), ("duplicate", "third")]
    assert projected[0]["words"][0]["start"] == pytest.approx(0.4)
    assert projected[1]["words"][0]["start"] == pytest.approx(3.3)


def test_webvtt_inline_word_times_and_srt_round_trip():
    source = (b"\xef\xbb\xbfWEBVTT\r\n\r\nNOTE comment\r\n\r\ncue-one\r\n"
              b"00:00.500 --> 00:02.000 align:center\r\n"
              b"<00:00.550><b>uno</b><00:00.800> <00:01.000>two &amp; three<00:01.400>\r\n")
    cues = studio_captions.parse_subtitles(source, "vtt", sha256(source).hexdigest())
    cue = cues[0]
    assert cue["text"] == "uno two & three"
    assert [(word["start"], word["end"]) for word in cue["words"]] == [(0.55, 0.8), (1.0, 1.4)]
    for fmt in ("vtt", "srt"):
        payload = studio_captions.format_subtitles(cues, fmt).encode()
        parsed = studio_captions.parse_subtitles(payload, fmt, sha256(payload).hexdigest())[0]
        assert parsed["text"] == cue["text"]
        assert parsed["words"] == (cue["words"] if fmt == "vtt" else [])
        assert (parsed["start"], parsed["end"]) == (0.5, 2.0)


def test_source_linked_srt_merges_contiguous_splits_but_keeps_repeated_placements():
    raw = b"1\n00:00:00,250 --> 00:00:01,750\nOne cue\n"
    cue, = studio_captions.parse_subtitles(raw, "srt", sha256(raw).hexdigest())
    track = {"id": "a", "muted": False}
    clips = [{"id": clip, "asset_id": "source", "track_id": "a", "start": pos, "in_point": first, "out_point": last}
             for clip, pos, first, last in [("left", 0, 0, 1), ("right", 1, 1, 2), ("repeat", 3, 0, 2)]]
    cues = studio_captions.project_captions({"captions": [{**cue, "asset_id": "source"}], "tracks": [track], "clips": clips})
    assert [(row["start"], row["end"], row["clip_ids"]) for row in cues] == [
        (.25, 1.75, ["left", "right"]), (3.25, 4.75, ["repeat"]),
    ]


@pytest.mark.parametrize("second", [(0.3, 0.65), (0.5, 0.5002)])
def test_webvtt_marks_unrepresentable_word_timing_instead_of_changing_it(second):
    cue = {"start": 0, "end": 1, "text": "one two", "words": [
        {"text": "one", "start": .1, "end": .45}, {"text": "two", "start": second[0], "end": second[1]},
    ]}
    payload = studio_captions.format_subtitles([cue], "vtt").encode()
    parsed, = studio_captions.parse_subtitles(payload, "vtt", sha256(payload).hexdigest())
    assert (parsed["text"], parsed["words"]) == ("one two", [])
    assert studio_captions.vtt_word_timing(cue) == "cue_only_unrepresentable_words"


def test_import_preserves_vtt_speaker_and_skips_empty_cue():
    data = b"WEBVTT\n\n1:00:00.000 --> 1:00:00.200\n\n1:00:01.000 --> 1:00:02.000\n<v Alice>Ciao &amp; hello</v>"
    cue, = studio_captions.parse_subtitles(data, "vtt", sha256(data).hexdigest())
    assert (cue["speaker"], cue["text"], cue["start"]) == ("Alice", "Ciao & hello", 3601)


def test_preflight_reports_export_timing_and_review_for_each_format(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    project = client.post("/api/studio/projects", json={"name": "Preflight"}).json()
    url = f"/api/studio/projects/{project['id']}"
    asset = client.post(url + "/assets", files={"file": ("sample.wav", source_bytes())}).json()
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = [{"id": "audio", "asset_id": asset["id"], "track_id": "track-1", "out_point": 1}]
    document["captions"] = [
        {"id": "overlap", "start": .1, "end": 1.2, "text": "one two", "words": [
            {"text": "one", "start": .1, "end": .6}, {"text": "two", "start": .4, "end": 1.2},
        ]},
        {"id": "short", "start": .3001, "end": .3004, "text": "Ciao"},
    ]
    save = client.put(url, json={"revision": 1, "document": document, "label": "Add captions"})
    assert save.status_code == 200, save.text
    for fmt in ("vtt", "srt"):
        endpoint = f"{url}/captions/{fmt}"
        params = {"revision": 2}
        check = client.get(endpoint, params={**params, "preflight": True}).json()
        report = client.get(endpoint, params={**params, "report": True}).json()
        file = client.get(endpoint, params=params)
        assert check == report["preflight"]
        assert report["export_sha256"] == sha256(file.content).hexdigest()
        assert check["status"] == "attention"
        assert check["media_end_ms"] == 1000
        assert check["counts"] == {"outside_media": 1, "cue_overlap": 2, "fast_reading": 1, "cue_rounded": 1,
                                   "vtt_word_timing_lost": int(fmt == "vtt"), "needs_review": 2}
        assert check["findings"][1]["cue_id"] == "short"
        assert (check["findings"][1]["start_ms"], check["findings"][1]["end_ms"]) == (300, 301)

    document["captions"] = [{"id": "clean", "start": .1, "end": .8, "text": "Ciao", "reviewed": True}]
    assert client.put(url, json={"revision": 2, "document": document, "label": "Reviewed"}).status_code == 200
    endpoint = url + "/captions/vtt"
    assert client.get(endpoint, params={"revision": 3, "preflight": True}).json()["status"] == "clear"
    assert client.get(endpoint, params={"revision": 2, "preflight": True}).json()["counts"]["needs_review"] == 2


def test_studio_transcription_keeps_language_and_source_time_for_each_region(tmp_path, monkeypatch):
    audio = pytest.importorskip("faster_whisper.audio")
    vad = pytest.importorskip("faster_whisper.vad")
    monkeypatch.setattr(audio, "decode_audio", lambda *_args, **_kwargs: np.zeros(48000))
    monkeypatch.setattr(vad, "get_speech_timestamps",
                        lambda *_args: [{"start": 0, "end": 16000}, {"start": 32000, "end": 48000}])
    outputs = iter((("it", "Ciao"), ("en", "Hello")))

    def fake_transcribe(samples, **options):
        assert len(samples) == 16000
        assert options["word_timestamps"] and not options["condition_on_previous_text"]
        language, label = next(outputs)
        word = SimpleNamespace(word=label, start=0.1, end=0.5, probability=0.9)
        cue = SimpleNamespace(text=label, start=0, end=0.9, avg_logprob=-0.2, words=[word])
        return iter([cue]), SimpleNamespace(language=language)

    monkeypatch.setattr(transcription, "_model", SimpleNamespace(transcribe=fake_transcribe))
    report = transcription.transcribe_caption_audio(tmp_path / "source.wav", lambda _: None)
    assert report["language"] == "mul"
    cue_it, cue_en = report["segments"]
    assert (cue_it["language"], cue_it["words"][0]["start"]) == ("it", 0.1)
    assert (cue_en["language"], cue_en["words"][0]["start"]) == ("en", 2.1)


def test_studio_captions_revision_generation_import_and_package(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(transcription, "_model", type("Model", (), {"transcribe": lambda self: None})())
    monkeypatch.setattr(transcription, "_model_label", "faster-whisper medium")
    model_calls = []
    monkeypatch.setattr(transcription, "_init_model", lambda **kwargs: model_calls.append(kwargs))
    monkeypatch.setattr(transcription, "transcribe_caption_audio", lambda path, progress: {"language": "it", "segments": [
        {"start": 0, "end": 1, "text": "Ciao mondo", "words": [
            {"word": "Ciao", "start": 0, "end": 0.4}, {"word": "mondo", "start": 0.45, "end": 0.95},
        ]}
    ]})
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name": "Subtitles"}).json()
    url = f"{projects}/{project['id']}"
    asset = client.post(url + "/assets", files={"file": ("sample.wav", source_bytes())}).json()
    # Existing projects and segment-only caches must stay readable. Generation upgrades the cache.
    studio.atomic_json(studio.transcript_path(project["id"], asset["id"]), {"segments": [{"text": "Old"}]})
    assert client.get(f"{url}/assets/{asset['id']}/transcript").json()["segments"][0]["text"] == "Old"
    job = client.post(url + "/jobs", json={"revision": 1, "kind": "captions", "asset_id": asset["id"]}).json()
    for _ in range(100):
        status = client.get(f"{url}/jobs/{job['id']}").json()
        if status["status"] != "running":
            break
        time.sleep(0.02)
    assert status["status"] == "complete", status
    assert model_calls == [{"local_only": True}]
    cue, = status["result"]["captions"]
    assert cue["language"] == "it" and cue["source_sha256"] == asset["sha256"]
    assert not cue["reviewed"]
    imported_file = b"1\n00:00:00,450 --> 00:00:00,900\nmanual\n"
    endpoint = url + "/captions/import"
    assert client.post(endpoint, files={"file": ("bad.srt", b"not subtitles")}).status_code == 422
    imported = client.post(endpoint, params={"asset_id": asset["id"]}, files={"file": ("source.srt", imported_file)}).json()
    assert imported["captions"][0]["source_sha256"] == sha256(imported_file).hexdigest()
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = [{"id": "trim", "asset_id": asset["id"], "track_id": "track-1", "in_point": .42, "out_point": 1}]
    document["captions"] = [{**cue, "reviewed": True}, *imported["captions"]]
    save = client.put(url, json={"revision": 1, "label": "Add captions", "document": document})
    assert save.status_code == 200, save.text
    assert [item["text"] for item in save.json()["caption_timeline"]] == ["mondo", "manual"]
    export = client.get(url + "/captions/vtt", params={"revision": 2})
    report = client.get(url + "/captions/vtt", params={"revision": 2, "report": True}).json()
    preflight = client.get(url + "/captions/vtt", params={"revision": 2, "preflight": True}).json()
    assert report["preflight"] == preflight
    assert preflight["counts"]["needs_review"] == 1
    assert preflight["counts"]["cue_overlap"] == 2
    assert preflight["findings"][0]["clip_id"] == "trim"
    assert client.get(url + "/captions/vtt", params={"revision": 1, "preflight": True}).json()["status"] == "empty"
    assert report["project_revision"] == 2 and report["unreviewed_count"] == 1
    assert report["report_generated_at"] and not report["review_identity_attested"]
    assert report["cues"][0]["source_start"] == .42
    assert report["cues"][0]["original_cue"]["reviewed_at"]
    assert report["cues"][0]["original_cue"]["text"] == "Ciao mondo"
    assert report["export_sha256"] == sha256(export.content).hexdigest()
    assert client.get(url + "/captions/vtt", params={"revision": 1}).status_code == 422
    package = client.get(complete(client, url, 2, "consolidate")["url"]).content
    reopened = client.post(projects + "/from-package", files={"file": ("captions.zip", package)})
    assert reopened.status_code == 200, reopened.text
    assert [item["text"] for item in reopened.json()["caption_timeline"]] == ["mondo", "manual"]
    assert reopened.json()["captions"][0]["asset_id"] != asset["id"]
    assert reopened.json()["captions"][0]["reviewed"]
