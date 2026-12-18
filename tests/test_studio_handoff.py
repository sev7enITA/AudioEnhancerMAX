"""A handoff review covers every Dialogue source the project package carries."""
from hashlib import sha256
import json
import time

import numpy as np
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services import dialogue, project_studio as studio, studio_handoff, studio_reviewer_response


def test_reviewer_preflight_addresses_orphan_and_muted_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))

    def synthesize(text, **_settings):
        phase = np.arange(dialogue.RATE, dtype=np.float32) / dialogue.RATE
        frequency = 300 if text.startswith("First") else 430
        return np.sin(2 * np.pi * frequency * phase) * 0.1, dialogue.RATE, {"engine":"test","execution":"local-cpu"}

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18862))
    project = client.post("/api/studio/projects", json={"name":"Private delivery name"}).json()
    root = f"/api/studio/projects/{project['id']}"
    reference = "private-contract-evidence"
    turns = [
        {"text":"First speech.","language":"en","voice_id":"voice-en",
         "voice_license":{"scope":"distribution","reference":reference}},
        {"text":"Second speech.","language":"en","voice_id":"voice-en"},
    ]
    spoken = client.post("/api/tts/dialogue", json={"turns":turns}).json()
    added = client.post(root+"/dialogue", json={"revision":1,"render_id":spoken["render_id"],"turns":turns}).json()
    first, second = [clip["asset_id"] for clip in added["clips"]]
    document = {key: added[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = document["clips"][:1]
    track = next(item for item in document["tracks"] if item["id"] == document["clips"][0]["track_id"])
    track["muted"] = True
    assert client.put(root,json={"revision":2,"document":document,"label":"Keep muted and preserved sources"}).status_code == 200
    response = client.get(root+"/reviewer-preflight?revision=3")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    proof = response.json()
    assert proof["voice_assets_checked"] == proof["packaged_assets"] == 2
    assert proof["status"] == "hold" and proof["recipient_authorization"] == "not-recorded"
    rows = {item["asset_id"]: item for item in proof["entries"]}
    assert rows[first]["scope"] == "distribution" and not rows[first]["hold_reasons"]
    assert rows[first]["license_reference_sha256"] == sha256(reference.encode()).hexdigest()
    assert rows[first]["clips"][0]["included_in_mix"] is False
    assert rows[second]["clips"] == [] and rows[second]["hold_reasons"] == ["voice-license-unrecorded"]
    assert reference not in response.text and "First speech." not in response.text
    assert client.get(root+"/reviewer-preflight?revision=2").status_code == 409
    assert client.get(root+"/reviewer-preflight?revision=3",headers={"Origin":"https://example.invalid"}).status_code == 403
    original,_pcm = studio.media_paths(project["id"],studio.read_asset(project["id"],first))
    original.write_bytes(b"Changed source")
    after = client.get(root+"/reviewer-preflight?revision=3").json()
    current_first = next(item for item in after["entries"] if item["asset_id"] == first)
    assert "local-source-integrity-unavailable" in current_first["hold_reasons"]
    assert client.get(root).json()["revision"] == 3
    blocked, details = reviewer_job(client, root, 3)
    assert details["status"] == "error" and "voice holds" in details["error"]
    assert client.get(blocked + "/file").status_code == 404


def reviewer_job(client, root, revision):
    args = {"kind": "reviewer-delivery", "revision": revision, "reviewer_delivery": {
        "recipient_reference": "offline-reviewer-test", "authorization_reference": "internal-grant-identifier",
        "disclosure_reviewed": True,
    }}
    reply = client.post(root+"/jobs", json=args)
    assert reply.status_code == 202, reply.text
    job = root + "/jobs/" + reply.json()["id"]
    for _ in range(250):
        current = client.get(job).json()
        if current["status"] != "running":
            return job, current
        time.sleep(0.01)
    raise AssertionError("Reviewer packaging did not finish")


def test_studio_signed_handoff_authorizes_package_and_verifies_exact_zip(tmp_path, monkeypatch):
    sender = tmp_path / "sender"
    monkeypatch.setattr(studio, "DATA_DIR", sender)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))
    monkeypatch.setattr(dialogue, "_synthesize_passage",
                        lambda _text, **_settings: (np.ones(dialogue.RATE, dtype=np.float32)*.1,
                                                    dialogue.RATE, {"engine":"test","execution":"local-cpu"}))
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18862))
    project = client.post("/api/studio/projects", json={"name":"Private delivery name"}).json()
    root = f"/api/studio/projects/{project['id']}"
    turns = [{"text":"Private synthetic script.", "language":"en", "voice_id":"voice-en",
              "voice_license":{"scope":"distribution","reference":"test-license-declaration"}}]
    spoken = client.post("/api/tts/dialogue", json={"turns":turns}).json()
    added = client.post(root+"/dialogue", json={"revision":1,"render_id":spoken["render_id"],"turns":turns}).json()
    before = client.get(root).json()
    assert before["revision"] == added["revision"] == 2
    assert client.post(root+"/jobs", json={"kind":"reviewer-delivery","revision":2,
                       "reviewer_delivery":{"recipient_reference":"r","authorization_reference":"a","disclosure_reviewed":False}}).status_code == 422
    job, current = reviewer_job(client, root, 2)
    assert current["status"] == "complete", current
    result = current["result"]
    zip_path, receipt = tmp_path/"reviewer.zip", tmp_path/"receipt.json"
    bytes_response = client.get(job + "/file")
    assert bytes_response.headers["content-type"] == "application/zip"
    zip_path.write_bytes(bytes_response.content)
    proof = client.get(result["report_url"])
    receipt.write_bytes(proof.content)
    assert proof.headers["cache-control"] == "no-store"
    assert all(secret not in proof.text for secret in ("Private", "offline-reviewer-test", "internal-grant-identifier",
                                                       "test-license-declaration"))
    claim = proof.json()["claim"]
    signer = proof.json()["signature"]["fingerprint"]
    assert claim["package_sha256"] == sha256(zip_path.read_bytes()).hexdigest()
    assert claim["recipient_reference_sha256"] == sha256(b"offline-reviewer-test").hexdigest()
    assert claim["project_revision"] == 2 and claim["generated_voice_sources"] == 1
    assert client.get(root).json() == before
    assert studio_handoff.verify_delivery(receipt, zip_path, signer) == {
        "signature":"valid", "signer_sha256":signer, "key_trust":"expected-key-matched", "package_integrity":"matches",
    }
    assert studio_handoff.verify_delivery(receipt, zip_path)["key_trust"] == "unconfirmed"
    assert studio_handoff.verify_delivery(receipt, zip_path, "0"*64)["key_trust"] == "expected-key-mismatch"
    assert client.get(result["preflight_url"]).json()["status"] == "ready-for-rights-review"
    clip_id = added["clips"][0]["id"]
    with pytest.raises(ValueError, match="independent receiving"):
        studio_reviewer_response.make_response(receipt, zip_path, signer, "offline-reviewer-test", {clip_id: "accepted"})
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path/"receiver")
    reopened = client.post("/api/studio/projects/from-package", files={"file":("reviewer.zip", zip_path.read_bytes())})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["clips"][0]["dialogue_review"] is None
    assert reopened.json()["clips"][0]["id"] == clip_id
    with pytest.raises(ValueError, match="recipient reference"):
        studio_reviewer_response.make_response(receipt, zip_path, signer, "another-reviewer", {clip_id: "accepted"})
    with pytest.raises(ValueError, match="valid listening decisions"):
        studio_reviewer_response.make_response(receipt, zip_path, signer, "offline-reviewer-test", {"unknown": "accepted"})
    returned = studio_reviewer_response.make_response(receipt, zip_path, signer, "offline-reviewer-test", {clip_id: "needs-work"})
    reply_path = tmp_path / "peer-review.json"
    reply_path.write_text(json.dumps(returned))
    assert all(value not in reply_path.read_text() for value in ("offline-reviewer-test", "Private synthetic script.", "test-license-declaration"))
    reviewer = returned["signature"]["fingerprint"]
    assert reviewer != signer
    assert returned["claim"]["delivery"]["delivery_receipt_sha256"] == sha256(proof.content).hexdigest()
    monkeypatch.setattr(studio, "DATA_DIR", sender)
    verified = studio_reviewer_response.verify_response(reply_path, receipt, zip_path, signer, reviewer)
    assert verified["key_trust"] == "expected-sender-and-reviewer-matched"
    assert verified["reviewed_clips"] == 1 and verified["unreviewed_clips"] == 0
    assert verified["events"] == [{"clip_id": clip_id, "audio_sha256": added["assets"][0]["sha256"], "decision": "needs-work"}]
    with pytest.raises(ValueError, match="receiving key"):
        studio_reviewer_response.verify_response(reply_path, receipt, zip_path, signer, "0"*64)
    content = zip_path.read_bytes()
    zip_path.write_bytes(content[:-1] + bytes([content[-1]^1]))
    assert studio_handoff.verify_delivery(receipt, zip_path, signer)["package_integrity"] == "mismatch"
    with pytest.raises(ValueError, match="does not match"):
        studio_reviewer_response.verify_response(reply_path, receipt, zip_path, signer, reviewer)
