from base64 import b64decode
from hashlib import sha256
import json

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.main import app
from app.services import dialogue_conversation as conversation, dialogue_live
from app.services import dialogue_conversation_receipt as receipt_signing
from app.services import dialogue_voice_activity as vad


ORIGIN = "http://127.0.0.1"
PATH = "/api/tts/dialogue/conversation"
NOTES = "A private session note."
QUESTIONS = ["I travel to Turin tomorrow.", "Which city?"]
ANSWERS = ["Have a safe trip.", "You are travelling to Turin tomorrow."]


@pytest.fixture
def local(tmp_path, monkeypatch):
    context = []
    questions = iter(QUESTIONS)

    class Detector:
        blocks = echo_blocks = 0
        speaking = False
        policy = {"engine": "test-detector"}

        def detect(self, packet):
            frame, _ = vad.HEADER.unpack_from(packet)
            self.blocks += 1
            self.speaking = not self.speaking
            return {"edge": "speech_start" if self.speaking else "speech_end",
                    "candidate_graph_frame": frame, "detected_graph_frame": frame}

    async def sentences(language, prompt):
        assert language == "en"
        context.append(json.loads(prompt))
        yield ANSWERS[len(context) - 1]

    monkeypatch.setattr(vad, "VoiceActivity", Detector)
    monkeypatch.setattr(conversation.engine, "prepare", lambda _: {"asr": {"engine": "test"}})
    monkeypatch.setattr(conversation.engine, "recognize", lambda *_: next(questions))
    monkeypatch.setattr(conversation.engine, "response_sentences", sentences)
    monkeypatch.setattr(conversation.engine, "speak", lambda *_: (b"\x20\x00" * 3200, {"engine": "test"}))
    monkeypatch.setattr(conversation, "get_output_path",
                        lambda identity, suffix, ext: tmp_path / (identity + suffix + ext))
    monkeypatch.setattr(receipt_signing, "KEY_DIRECTORY", tmp_path / "conversation-key")
    return TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 14011)), context


def connect(client, origin=ORIGIN):
    return client.websocket_connect("ws://127.0.0.1" + PATH, headers={"Origin": origin},
                                    subprotocols=[dialogue_live.PROTOCOL])


def start(wire, voice_license=None):
    wire.send_json({"type": "start", "language": "en", "context": NOTES, "voice_license": voice_license})
    assert wire.receive_json()["type"] == "preparing"
    assert wire.receive_json()["type"] == "start"


def mic(wire, frame):
    wire.send_bytes(vad.HEADER.pack(frame, 0) + bytes(vad.BLOCK * 2))


def turn_begin(wire, turn, frame):
    mic(wire, frame)
    assert wire.receive_json() == {"type": "listening", "turn": turn}
    mic(wire, frame + vad.BLOCK)
    assert wire.receive_json() == {"type": "working", "turn": turn}
    assert wire.receive_json() == {"type": "transcript", "turn": turn, "text": QUESTIONS[turn - 1], "final": True}
    assert wire.receive_json() == {"type": "reply", "turn": turn}
    assert wire.receive_json() == {"type": "answer", "turn": turn, "text": ANSWERS[turn - 1]}


def played(wire, turn, graph_frame):
    pcm = bytearray()
    while (packet := wire.receive_json())["type"] == "audio":
        assert packet["offset"] == len(pcm) // 2
        if not pcm:
            wire.send_json({"type": "first_audio", "turn": turn, "graph_frame": graph_frame})
        pcm.extend(b64decode(packet["pcm"]))
        wire.send_json({"type": "played", "turn": turn, "frame": len(pcm) // 2})
    assert packet == {"type": "reply_end", "turn": turn, "frames": len(pcm) // 2}
    wire.send_json({"type": "finished", "turn": turn, "frame": len(pcm) // 2})
    assert wire.receive_json() == {"type": "ready", "turn": turn}
    return sha256(pcm).hexdigest()


def test_context_and_playback_evidence(local, tmp_path):
    client, context = local
    declaration = {"reference": "conversation-fixture-terms", "scope": "local-review"}
    with connect(client) as wire:
        start(wire, declaration)
        turn_begin(wire, 1, 0)
        first = played(wire, 1, 24000)
        turn_begin(wire, 2, 48000)
        second = played(wire, 2, 72000)
        wire.send_json({"type": "stop"})
        receipt = wire.receive_json()

    assert context[1]["conversation"] == [{"role": "user", "text": QUESTIONS[0]},
                                         {"role": "assistant", "text": ANSWERS[0]},
                                         {"role": "user", "text": QUESTIONS[1]}]
    report = receipt["report"]
    assert report["status"] == "stopped"
    assert report["notes_sha256"] == sha256(NOTES.encode()).hexdigest()
    assert report["models"]["activity"]["engine"] == "test-detector"
    assert report["governance"]["human_review"] == "unreviewed"
    assert all(turn["governance"]["voice_license"] == {"status": "operator-declared", **declaration}
               for turn in report["turns"])
    assert all(turn["governance"]["speech_model"]["status"] == "not-exposed" for turn in report["turns"])
    assert [turn["pcm_sha256"] for turn in report["turns"]] == [first, second]
    assert [turn["quiet_to_first_audio_ms"] for turn in report["turns"]] == [968, 968]
    assert all(turn["status"] == "complete" for turn in report["turns"])
    assert report["microphone"]["raw_audio_saved"] is False
    assert report["microphone"]["conversation_text_saved"] is False
    saved = tmp_path / receipt["report_url"].rsplit("/", 1)[-1]
    assert json.loads(saved.read_bytes()) == report
    assert receipt["report_json"].encode("utf-8") == saved.read_bytes()
    assert all(secret not in saved.read_text() for secret in [NOTES, *QUESTIONS, *ANSWERS])
    assert receipt_signing.verify_file(saved)["key_trust"] == "unconfirmed"
    expected = receipt_signing.studio_file_identity.key_fingerprint(
        receipt_signing.studio_file_identity.signing_key(receipt_signing.KEY_DIRECTORY))
    verified = receipt_signing.verify_file(saved, expected)
    assert verified["signature"] == "valid"
    assert verified["key_trust"] == "expected-key-matched"
    assert verified["file_sha256"] == sha256(saved.read_bytes()).hexdigest()
    assert receipt_signing.verify_file(saved, "0" * 64)["key_trust"] == "expected-key-mismatch"
    report["turns"][0]["played_frames"] += 1
    modified = tmp_path / "modified.json"
    modified.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="signature"):
        receipt_signing.verify_file(modified, expected)


def test_speech_interrupts_unplayed_reply_and_excludes_it_from_context(local):
    client, context = local
    with connect(client) as wire:
        start(wire)
        turn_begin(wire, 1, 0)
        assert wire.receive_json()["type"] == "audio"
        mic(wire, 48000)
        while (item := wire.receive_json())["type"] in {"audio", "reply_end"}:
            pass
        assert item == {"type": "discard", "turn": 1}
        assert wire.receive_json() == {"type": "listening", "turn": 2}
        wire.send_json({"type": "finished", "turn": 1, "frame": 3200})
        mic(wire, 48000 + vad.BLOCK)
        assert wire.receive_json() == {"type": "working", "turn": 2}
        assert wire.receive_json()["type"] == "transcript"
        assert wire.receive_json() == {"type": "reply", "turn": 2}
        assert wire.receive_json()["type"] == "answer"
        played(wire, 2, 72000)
        wire.send_json({"type": "stop"})
        report = wire.receive_json()["report"]

    assert [turn["status"] for turn in report["turns"]] == ["interrupted", "complete"]
    assert report["turns"][0]["played_frames"] == 0
    assert context[1]["conversation"] == [{"role": "user", "text": question} for question in QUESTIONS]


def test_requires_loopback_and_same_origin(local):
    client, _ = local
    with pytest.raises(WebSocketDisconnect), connect(client, "https://example.net"):
        pass
    remote = TestClient(app, base_url=ORIGIN, client=("192.0.2.1", 14011))
    with pytest.raises(WebSocketDisconnect), connect(remote):
        pass


def test_strict_offline_profile_explains_unavailable_speech_helpers(local, monkeypatch):
    client, _ = local
    monkeypatch.setenv("AEMAX_OFFLINE_PROFILE", "1")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == {
        "available": False,
        "reason": "The strict Offline launch profile disables the macOS speech helpers.",
    }


def test_conversation_evidence_survives_unavailable_signing_key(local, monkeypatch, tmp_path):
    client, _ = local
    monkeypatch.setattr(receipt_signing, "KEY_DIRECTORY", tmp_path / "blocked-key")
    receipt_signing.KEY_DIRECTORY.write_bytes(b"fixture path is a file")
    with connect(client) as wire:
        start(wire)
        wire.send_json({"type": "stop"})
        receipt = wire.receive_json()
    assert "receipt_signature" not in receipt["report"]
    saved = tmp_path / receipt["report_url"].rsplit("/", 1)[-1]
    with pytest.raises(ValueError, match="has no signature"):
        receipt_signing.verify_file(saved)


def test_received_conversation_report_verification_is_bounded_and_same_origin(local):
    client, _ = local
    with connect(client) as wire:
        start(wire)
        wire.send_json({"type": "stop"})
        receipt = wire.receive_json()
    endpoint = "/api/verify/conversation-report"
    binary = {"Content-Type": "application/octet-stream"}
    content = receipt["report_json"].encode("utf-8")
    response = client.post(endpoint, content=content, headers=binary)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "schema": "audioenhancermax.dialogue-conversation-verification/v1",
        "scope": "signed-conversation-report",
        "file_sha256": sha256(content).hexdigest(),
        "signature": "valid",
        "signer_sha256": receipt["report"]["receipt_signature"]["fingerprint"],
        "expected_signer_sha256": None,
        "key_trust": "unconfirmed",
    }
    assert client.post(endpoint, content=content, headers={**binary, "Origin":"https://example.net"}).status_code == 403
    assert client.post(endpoint, content=content).status_code == 415
    assert client.post(endpoint, content=b"." * (receipt_signing.MAX_BYTES + 1), headers=binary).status_code == 413
    malformed = {**binary, "X-AEMAX-Expected-Signer":"unexpected"}
    assert client.post(endpoint, content=content, headers=malformed).status_code == 422
