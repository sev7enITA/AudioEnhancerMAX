from base64 import b64decode
from hashlib import sha256
import json

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import numpy as np
import pytest
import soundfile as sf

from app.main import app
from app.services import dialogue, dialogue_live


PATH = "/api/tts/dialogue/live"
ORIGIN = "http://127.0.0.1"
START = {"type": "start", "request": {"turns": [{"text": "Test local live playback.", "voice_id": "test"}]}}


@pytest.fixture
def local(tmp_path, monkeypatch):
    file_path = lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext)
    monkeypatch.setattr(dialogue, "get_output_path", file_path)
    monkeypatch.setattr(dialogue_live, "get_output_path", file_path)

    def synthesize(*_, **_options):
        return np.sin(np.arange(60000, dtype=np.float32) * 0.13) * 0.12, dialogue.RATE, {
            "engine": "test", "execution": "local-cpu",
        }

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    return TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 14011))


def connect(client, origin=ORIGIN):
    return client.websocket_connect("ws://127.0.0.1" + PATH, headers={"Origin": origin},
                                    subprotocols=[dialogue_live.PROTOCOL])


def test_live_requires_loopback_and_same_origin(local):
    with pytest.raises(WebSocketDisconnect), connect(local, "https://example.net"):
        pass
    remote = TestClient(app, base_url=ORIGIN, client=("192.0.2.1", 14011))
    with pytest.raises(WebSocketDisconnect), connect(remote):
        pass


def test_resume_preserves_exact_frame_and_binds_final_receipt(local, tmp_path):
    with connect(local) as wire:
        wire.send_json(START)
        opened = wire.receive_json()
        assert opened["type"] == "start" and opened["sample_rate"] == dialogue.RATE
        first = wire.receive_json()
        pcm = bytearray(b64decode(first["pcm"]))
        processed = first["frames"]
        wire.send_json({"type": "interrupt", "id": 1})
        while (item := wire.receive_json())["type"] == "audio":
            assert item["offset"] == processed
            pcm.extend(b64decode(item["pcm"]))
            processed += item["frames"]
        assert item["type"] == "ack" and item["event"]["type"] == "interrupt"
        assert processed == item["event"]["sent_frame"] <= opened["window_frames"]

        cut = first["frames"] // 2
        wire.send_json({"type": "checkpoint", "id": 1, "frame": cut})
        wire.send_json({"type": "resume", "id": 2, "frame": cut})
        resumed = wire.receive_json()
        assert resumed["type"] == "ack" and resumed["event"]["resume_frame"] == cut
        wire.send_json({"type": "played", "frame": processed})
        while (item := wire.receive_json())["type"] == "audio":
            assert item["offset"] == processed
            pcm.extend(b64decode(item["pcm"]))
            processed += item["frames"]
            wire.send_json({"type": "played", "frame": processed})
        assert item == {"type": "rendered", "frames": processed}
        wire.send_json({"type": "finish", "frame": processed})
        receipt = wire.receive_json()

    report = receipt["report"]
    assert report["status"] == "complete"
    assert report["delivered_pcm_sha256"] == sha256(pcm).hexdigest() == report["render"]["stream"]["pcm_sha256"]
    assert report["events"][0]["cut_frame"] == report["events"][1]["resume_frame"] == cut
    assert report["reported_played_frames"] == report["sent_frames"] == processed
    result = report["render"]["result"]
    wav, rate = sf.read(tmp_path / result["audio_url"].rsplit("/", 1)[-1], dtype="int16")
    assert rate == dialogue.RATE and wav.astype("<i2").tobytes() == pcm
    stored = tmp_path / receipt["report_url"].rsplit("/", 1)[-1]
    assert json.loads(stored.read_bytes()) == report
    assert START["request"]["turns"][0]["text"] not in stored.read_text()


def test_live_rejects_a_resume_with_a_changed_cursor(local):
    with connect(local) as wire:
        wire.send_json(START)
        assert wire.receive_json()["type"] == "start"
        assert wire.receive_json()["type"] == "audio"
        wire.send_json({"type": "interrupt", "id": 1})
        while (item := wire.receive_json())["type"] == "audio":
            pass
        assert item["type"] == "ack"
        wire.send_json({"type": "checkpoint", "id": 1, "frame": 10})
        wire.send_json({"type": "resume", "id": 2, "frame": 11})
        rejected = wire.receive_json()
        assert rejected["report"]["status"] == "failed"
        assert "exact interruption cursor" in rejected["message"]
        assert rejected["report"]["render"] is None


def test_live_can_stop_without_finalizing_a_mix(local, tmp_path):
    with connect(local) as wire:
        wire.send_json(START)
        assert wire.receive_json()["type"] == "start"
        wire.send_json({"type": "stop"})
        while (item := wire.receive_json())["type"] == "audio":
            pass
        assert item["report"]["status"] == "stopped" and item["report"]["render"] is None
        assert not list(tmp_path.glob("*.wav"))


def test_voice_controls_are_bound_to_detector_edges_without_saving_input(local, monkeypatch, tmp_path):
    class Detector:
        blocks = 0
        echo_blocks = 0
        policy = {"engine": "test"}

        def detect(self, packet):
            self.blocks += 1
            return {"edge": "speech_start" if self.blocks == 1 else "speech_end",
                    "candidate_graph_frame": packet[0], "detected_graph_frame": packet[0] + 768}

    monkeypatch.setattr(dialogue_live.dialogue_voice_activity, "VoiceActivity", Detector)

    def receive(wire, kind):
        while (item := wire.receive_json())["type"] == "audio":
            pass
        assert item["type"] == kind, item
        return item

    with connect(local) as wire:
        wire.send_json(START)
        assert wire.receive_json()["type"] == "start"
        assert wire.receive_json()["type"] == "audio"
        wire.send_json({"type": "microphone_on", "capture_id": 1, "echo_cancellation": True})
        assert receive(wire, "microphone_ready")["capture_id"] == 1
        wire.send_bytes(b"synthetic test marker")
        edge = receive(wire, "voice_edge")["event"]
        wire.send_json({"type": "interrupt", "id": 1, "source": "voice", "edge_id": edge["id"]})
        assert receive(wire, "ack")["event"]["source"] == "voice"
        wire.send_json({"type": "checkpoint", "id": 1, "frame": 120})
        wire.send_bytes(b"next synthetic test marker")
        edge = receive(wire, "voice_edge")["event"]
        wire.send_json({"type": "resume", "id": 2, "source": "voice", "edge_id": edge["id"], "frame": 120})
        assert receive(wire, "ack")["event"]["resume_frame"] == 120
        wire.send_json({"type": "stop"})
        report = receive(wire, "receipt")["report"]

    assert report["status"] == "stopped"
    assert report["voice_interruption"]["microphone_audio_saved"] is False
    assert report["voice_interruption"]["captures"][0]["blocks"] == 2
    assert [entry["source"] for entry in report["events"]] == ["voice", "voice"]
    assert "synthetic test marker" not in json.dumps(report)
    for artifact in tmp_path.glob("*"):
        assert b"synthetic test marker" not in artifact.read_bytes()
