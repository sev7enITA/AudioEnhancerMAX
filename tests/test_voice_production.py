import io
import time

import av
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

import app.main as main
from app.models.schemas import ProcessingOptions
from app.services import batch_presets, dialogue, folder_intake, longform_voice, project_studio as studio
from app.services import project_studio_routes, studio_dubbing, studio_video_delivery, studio_voice_checks, tts
from app.services.artifact_store import sha256_file
from app.services.speech_vocabulary import Vocabulary


def local_client():
    return TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))


def await_job(client, endpoint):
    for _ in range(250):
        value = client.get(endpoint).json()
        if value["status"] != "running":
            return value
        time.sleep(0.01)
    pytest.fail("Studio job timed out")


def test_interrupted_batch_resume_keeps_prior_result(tmp_path, monkeypatch):
    monkeypatch.setattr(batch_presets, "BATCH_DIR", tmp_path)
    calls = []

    async def process(request):
        calls.append(request.file_id)
        return {"output_url": "/outputs/resumed.wav", "revision": "new", "artifact_sha256": "a" * 64}

    monkeypatch.setattr(main, "process_audio", process)
    job = batch_presets.create_batch_job("interrupted", ["first", "second", "second"], ProcessingOptions())
    batch_presets.update_batch_progress(job, "first", {"status": "completed", "revision": "first-render"})
    batch = local_client()
    with batch:
        route = "/api/batch/interrupted"
        assert batch.get(route).json()["status"] == "interrupted"
        assert batch.post(route + "/resume").status_code == 202
        for _ in range(100):
            saved = batch.get(route).json()
            if saved["status"] == "completed":
                break
            time.sleep(0.01)
        assert saved["results"]["first"]["revision"] == "first-render"
        assert saved["results"]["second"]["revision"] == "new"
        assert calls == ["second"]
        assert batch.post(route + "/resume").status_code == 409


def test_caption_dub_stages_reviewed_slot_and_keeps_source(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))
    voice = {"id": "test-en", "name": "English", "language": "en-US", "engine": "macos"}
    monkeypatch.setattr(studio_dubbing, "selected_voices", lambda: {voice["id"]: voice})
    calls = []

    def synthesize(text, **_settings):
        calls.append(text)
        return np.linspace(-0.02, 0.02, 4800, dtype=np.float32), dialogue.RATE, {"engine": "test", "execution": "local-cpu"}

    monkeypatch.setattr(tts, "_synthesize_passage", synthesize)
    client = local_client()
    project = client.post("/api/studio/projects", json={"name": "Caption dub"}).json()
    root = f"/api/studio/projects/{project['id']}"
    buffer = io.BytesIO()
    sf.write(buffer, np.zeros(2 * studio.RATE), studio.RATE, format="WAV")
    imported = client.post(root + "/assets", files={"file": ("recording.wav", buffer.getvalue())}).json()
    asset = imported.get("asset", imported)
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = [{"id": "source", "asset_id": asset["id"], "track_id": document["tracks"][0]["id"],
                           "out_point": 2.0}]
    document["captions"] = [{"id": "caption", "asset_id": asset["id"], "text": "Una prova.", "start": 0.25,
                             "end": 0.9, "language": "it", "speaker": "A", "reviewed": True}]
    assert client.put(root, json={"revision": 1, "document": document, "label": "Reviewed source"}).status_code == 200
    plan = client.get(root + "/dubbing?revision=2&source_mode=captions").json()
    cue = plan["turns"][0]
    assert cue["speaker"] == "A" and cue["start"] == 0.25
    srt = b"1\n00:00:00,250 --> 00:00:00,900\nOne test.\n"
    paired = client.post(root + "/dubbing/import-srt", data={"revision": 2}, files={"file": ("dub.srt", srt)})
    assert paired.json()["lines"][cue["clip_id"]] == "One test."
    body = {"revision": 2, "kind": "dubbing-comparison", "dubbing": {"source_mode": "captions", "language": "en",
            "turns": [{"clip_id": cue["clip_id"], "turn": {"text": "One test.", "voice_id": voice["id"], "language": "en-US"}}]}}
    for expected in [False, True]:
        reply = client.post(root + "/jobs", json=body).json()
        endpoint = root + "/jobs/" + reply["id"]
        result = await_job(client, endpoint)
        assert result["status"] == "complete", result
        assert result["result"]["turn_checks"][0]["reused"] is expected
    assert calls == ["One test."]
    project_studio_routes.jobs.pop(reply["id"])
    assert client.get(endpoint).json()["status"] == "complete"
    applied = client.post(root + "/dubbing/apply?source_mode=captions", json={"revision":2, "preview_id":reply["id"]})
    assert applied.status_code == 200, applied.text
    revised = applied.json()
    assert revised["clips"][0]["asset_id"] == asset["id"]
    assert revised["tracks"][-1]["muted"] is True
    assert revised["clips"][-1]["start"] == 0.25
    assert client.post(root + "/dubbing/apply?source_mode=captions", json={"revision":2, "preview_id":reply["id"]}).status_code == 409


def test_caption_vocabulary_keeps_machine_text_and_word_times():
    rules = Vocabulary(hints=["Luigi Rossi"], replacements={"Mario": "Luigi", "Luigi": "Luca"})
    raw = {"start":1, "end":2, "text":"Mario Rossi", "words":[{"word":"Mario", "start":1, "end":1.4}]}
    corrected = rules.correct(raw)
    assert corrected["text"] == "Luigi Rossi" and corrected["asr_text"] == "Mario Rossi"
    assert corrected["asr_words"] == raw["words"] and "words" not in corrected
    assert raw["text"] == "Mario Rossi"
    assert studio_voice_checks.compare_words("Luigi Rossi", "Luigi", "it") == 0.5


def test_narration_plan_maps_voice_changes_per_chapter():
    voices = {"en": {"language":"en-US"}, "it": {"language":"it-IT"}}
    request = longform_voice.BookRequest(title="Test", script="# One\nExample\n# Two\n[voice:Maria] Prova",
                                         voice_id="en", cast={"Maria":"it"})
    chapters = longform_voice.chapter_plan(request, voices)
    assert [chapter["title"] for chapter in chapters] == ["One", "Two"]
    assert [chapter["turns"][0]["turn"]["voice_id"] for chapter in chapters] == ["en", "it"]
    with pytest.raises(ValueError, match="assign a voice"):
        longform_voice.chapter_plan(request.model_copy(update={"cast":{}}), voices)


def test_folder_intake_waits_for_stable_media_and_excludes_links(tmp_path, monkeypatch):
    time_value = [0.0]
    monkeypatch.setattr(folder_intake, "monotonic", lambda: time_value[0])
    root = tmp_path / "watched"
    root.mkdir()
    path = root / "clip.wav"
    sf.write(path, np.zeros(48000), 48000)
    (root / "linked.wav").symlink_to(path)
    info = folder_intake.register_native(root)
    try:
        assert folder_intake.scan(info["token"]) == []
        time_value[0] = 4.0
        assert [item["name"] for item in folder_intake.scan(info["token"])] == ["clip.wav"]
    finally:
        folder_intake.stop(info["token"])


def test_mux_preserves_picture_and_adds_selectable_audio(tmp_path):
    if not studio_video_delivery.ffmpeg_binary():
        pytest.skip("FFmpeg is an optional runtime for MP4 delivery")
    source = tmp_path / "source.mp4"
    sound = tmp_path / "audio.wav"
    with av.open(str(source), mode="w") as container:
        picture = container.add_stream("libx264", rate=25)
        picture.width = picture.height = 32
        picture.pix_fmt = "yuv420p"
        original = container.add_stream("aac", rate=48000)
        original.layout = "mono"
        for _ in range(25):
            frame = av.VideoFrame.from_ndarray(np.zeros((32,32,3), dtype=np.uint8), format="rgb24")
            for packet in picture.encode(frame):
                container.mux(packet)
        for packet in picture.encode(None):
            container.mux(packet)
        for i in range(46):
            frame = av.AudioFrame.from_ndarray(np.zeros((1,1024), dtype=np.float32), format="fltp", layout="mono")
            frame.sample_rate = 48000
            frame.pts = 1024 * i
            for packet in original.encode(frame):
                container.mux(packet)
        for packet in original.encode(None):
            container.mux(packet)
    sf.write(sound, np.zeros(24000), 48000)
    digest = sha256_file(source)
    output = tmp_path / "delivery.mp4"
    result = studio_video_delivery.mux(source, sound, output, studio_video_delivery.VideoDelivery(language="it"), lambda _: None)
    assert sha256_file(source) == digest and result["audio_tracks"] == 2
    with av.open(str(source)) as src, av.open(str(output)) as dst:
        assert [bytes(packet) for packet in src.demux(video=0)] == [bytes(packet) for packet in dst.demux(video=0)]
        assert dst.streams.audio[1].metadata["language"] == "ita"
    second = tmp_path / "other.wav"
    marker = np.zeros(24000)
    marker[10000:10008] = 0.25
    sf.write(second, marker, 48000)
    combined = tmp_path / "multilingual.mp4"
    tracks = [(sound, studio_video_delivery.AudioLabel(language="fr", title="French review")),
              (second, studio_video_delivery.AudioLabel(language="es", title="Spanish review"))]
    multiple = studio_video_delivery.mux_tracks(source, tracks, combined, lambda _: None)
    assert multiple["audio_tracks"] == 3 and multiple["alternate_languages"] == ["fra", "spa"]
    assert multiple["verbatim_stream_packet_sha256"] == result["verbatim_stream_packet_sha256"]
    with av.open(str(combined)) as dst:
        assert [audio.metadata["handler_name"] for audio in list(dst.streams.audio)[1:]] == ["French review", "Spanish review"]
    saved = sha256_file(combined)
    with pytest.raises(ValueError, match="distinct language"):
        studio_video_delivery.mux_tracks(source, [tracks[0], tracks[0]], combined, lambda _: None)
    assert saved == sha256_file(combined)
