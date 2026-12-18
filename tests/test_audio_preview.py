import asyncio
from base64 import b64decode
from hashlib import sha256
import io
import json
from threading import Event

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.models.schemas import DialogueRequest, DialogueTurn
from app.services import audio_preview, dialogue, project_studio as studio
from test_project_studio import complete


def pcm_from(events):
    audio = [event for event in events if event["type"] == "audio"]
    offset = 0
    for event in audio:
        assert event["offset"] == offset
        offset += event["frames"]
    pcm = b"".join(b64decode(event["pcm"]) for event in audio)
    evidence = events[-1]["stream"]
    assert evidence["frame_count"] == offset
    assert evidence["pcm_sha256"] == sha256(pcm).hexdigest()
    return pcm


def sine():
    return (np.sin(np.arange(6000, dtype=np.float32) * 0.13) * 0.12, dialogue.RATE,
            {"engine": "test", "execution": "local-cpu"})


def test_dialogue_sends_signal_before_later_passages_and_binds_final_wav(tmp_path, monkeypatch):
    allow_next = Event()

    def synthesize(text, **_):
        if text == "Second phrase.":
            assert allow_next.wait(timeout=4)
        return sine()

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda name, suffix, ext=".wav": tmp_path / (name + suffix + ext))
    script = DialogueRequest(turns=[
        DialogueTurn(text="[pause] First phrase. [pause] Second phrase.", voice_id="test"),
    ])

    async def listen():
        transfer = audio_preview.stream(
            lambda preview: dialogue.render_dialogue(script, version="test", build="test", preview=preview),
            rate=dialogue.RATE, channels=1, scope="dialogue", version="test", build="test",
        )
        events = []
        async for part in transfer.body_iterator:
            item = json.loads(part)
            events.append(item)
            if item.get("first_signal") is not None:
                assert not list(tmp_path.glob("*.wav"))
                allow_next.set()
        return events

    try:
        events = asyncio.run(asyncio.wait_for(listen(), timeout=6))
    finally:
        allow_next.set()
    raw = pcm_from(events)
    done = events[-1]
    result = done["result"]
    report = json.loads((tmp_path / result["report_url"].rsplit("/", 1)[-1]).read_bytes())
    pcm, rate = sf.read(tmp_path / result["audio_url"].rsplit("/", 1)[-1], dtype="int16")
    assert rate == dialogue.RATE and pcm.astype("<i2").tobytes() == raw
    assert report["stream"] == done["stream"]
    assert done["stream"]["first_signal_frame"] >= round(0.35 * rate)
    assert done["stream"]["first_chunk_ms"] <= done["stream"]["first_signal_ms"]
    assert "First phrase" not in json.dumps(report)


def test_abandoning_stream_stops_publication(monkeypatch, tmp_path):
    stopped = Event()
    monkeypatch.setattr(dialogue, "_synthesize_passage", lambda *_args, **_kw: sine())
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda name, suffix, ext=".wav": tmp_path / (name + suffix + ext))
    script = DialogueRequest(turns=[DialogueTurn(text="Stop here.", voice_id="test")] * 12)

    def render(preview):
        try:
            dialogue.render_dialogue(script, version="test", build="test", preview=preview)
        finally:
            stopped.set()

    async def abandon():
        response = audio_preview.stream(render, rate=dialogue.RATE, channels=1, scope="dialogue",
                                        version="test", build="test")
        events = response.body_iterator
        assert json.loads(await anext(events))["type"] == "start"
        assert json.loads(await anext(events))["type"] == "audio"
        await events.aclose()
        assert await asyncio.to_thread(stopped.wait, 2)

    asyncio.run(abandon())
    assert not list(tmp_path.glob("*.wav"))
    assert not list(tmp_path.glob("*.json"))


def test_studio_stream_pins_revision_and_shares_export_mixer(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "_synthesize_passage", lambda *_args, **_kw: sine())
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda name, suffix, ext=".wav": tmp_path / (name + suffix + ext))
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name":"Stream QA"}).json()
    url = f"{projects}/{project['id']}"
    turn = {"text":"Original source.", "voice_id":"test", "language":"en"}
    original = client.post("/api/tts/dialogue", json={"turns":[turn]}).json()
    added = client.post(url + "/dialogue", json={"revision":1, "render_id":original["render_id"], "turns":[turn]}).json()
    preview_effect = client.post(url + "/effects/preview", json={
        "revision":2, "start":0, "recipe":{"sound":"rain", "duration":0.55}, "seed":81,
    }).json()
    mixed = client.post(url + "/effects/apply", json={"revision":2, "preview_id":preview_effect["preview_id"]}).json()
    assert client.post(url + "/preview/stream", json={"revision":3},
                       headers={"Origin":"https://example.net"}).status_code == 403
    response = client.post(url + "/preview/stream", json={"revision":3})
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(part) for part in response.iter_lines()]
    raw = pcm_from(events)
    assert events[-1]["stream"]["channels"] == 2
    assert events[-1]["result"]["revision"] == mixed["revision"] == 3
    assert len(events[-1]["result"]["sources"]) == 2
    delivery = complete(client, url, 3, "render")
    wav, rate = sf.read(io.BytesIO(client.get(delivery["url"]).content), dtype="int16")
    streamed = np.frombuffer(raw, dtype="<i2").reshape(-1, 2)
    assert rate == 48000 and wav.shape == streamed.shape
    assert np.max(np.abs(wav.astype(np.int32) - streamed)) <= 1

    clip = added["clips"][0]
    take_url = f"{url}/dialogue/{clip['id']}"
    audition = client.post(take_url + "/preview/stream", json={"revision":3, "turn":{**turn, "text":"Revised."}})
    take_events = [json.loads(part) for part in audition.iter_lines()]
    pcm_from(take_events)
    assert take_events[-1]["stream"]["target"]["clip_id"] == clip["id"]
    result = take_events[-1]["result"]
    applied = client.post(take_url + "/apply", json={"revision":3, "render_id":result["render_id"]})
    assert applied.status_code == 200 and applied.json()["revision"] == 4
    stale = client.post(url + "/preview/stream", json={"revision":3})
    stale_events = [json.loads(part) for part in stale.iter_lines()]
    assert [event["type"] for event in stale_events] == ["start", "error"]
