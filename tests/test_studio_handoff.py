"""A handoff review covers every Dialogue source the project package carries."""
from hashlib import sha256

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.services import dialogue, project_studio as studio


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
