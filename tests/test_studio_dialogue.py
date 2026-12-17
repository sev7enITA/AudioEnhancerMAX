import hashlib

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.services import dialogue, project_studio as studio
from test_project_studio import complete


def test_dialogue_preview_replace_review_and_portable_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))
    calls = []

    def synthesize(text, **settings):
        calls.append(text)
        signal = np.sin(np.arange(dialogue.RATE, dtype=np.float32) * (0.04 + len(calls) * 0.01)) * 0.15
        return signal, dialogue.RATE, {"engine": "test", "execution": "local-cpu"}

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name": "Bilingual"}).json()
    url = f"{projects}/{project['id']}"
    turns = [
        {"text": "Prima battuta.", "language": "it", "voice_id": "voice-it"},
        {"text": "Second turn.", "language": "en", "voice_id": "voice-en"},
    ]
    rendered = client.post("/api/tts/dialogue", json={"turns": turns})
    assert rendered.status_code == 200, rendered.text
    original = {"revision": 1, "render_id": rendered.json()["render_id"], "turns": turns}
    falsified = {**original, "turns": [{**turns[0], "text": "Altered."}, turns[1]]}
    assert client.post(url + "/dialogue", json=falsified).status_code == 422
    assert client.get(url).json()["assets"] == []

    added = client.post(url + "/dialogue", json=original)
    assert added.status_code == 200, added.text
    base = added.json()
    assert base["revision"] == 2 and len(base["clips"]) == 2
    first, second = base["clips"]
    assert round((second["start"] - first["out_point"]) * studio.RATE) == 8640
    original_assets = {asset["id"]: asset for asset in base["assets"]}
    target = f"{url}/dialogue/{first['id']}"
    assert client.post(target + "/apply", json={"revision": 2, "render_id": original["render_id"]}).status_code == 422

    confirmation = client.post(target + "/review", json={"revision": 2})
    assert confirmation.status_code == 200, confirmation.text
    assert confirmation.json()["clips"][0]["dialogue_review"]["revision"] == 3
    preview = client.post(target + "/preview", json={
        "revision": 3, "turn": {**turns[0], "text": "Prima battuta corretta."},
    })
    assert preview.status_code == 200, preview.text
    assert client.get(url).json()["revision"] == 3
    assert calls == ["Prima battuta.", "Second turn.", "Prima battuta corretta."]

    replaced = client.post(target + "/apply", json={"revision": 3, "render_id": preview.json()["render_id"]})
    assert replaced.status_code == 200, replaced.text
    state = replaced.json()
    applied, unchanged = state["clips"]
    assert state["revision"] == 4 and len(state["assets"]) == 3
    assert unchanged == second
    assert applied["id"] == first["id"] and applied["start"] == first["start"]
    assert applied["asset_id"] != first["asset_id"] and applied["dialogue_review"] is None
    assert calls == ["Prima battuta.", "Second turn.", "Prima battuta corretta."]
    replacement = next(item for item in state["assets"] if item["id"] == applied["asset_id"])
    assert replacement["dialogue"]["take"]["previous_source_sha256"] == original_assets[first["asset_id"]]["sha256"]
    assert client.post(target + "/apply", json={"revision": 3, "render_id": preview.json()["render_id"]}).status_code == 409

    reviewed = client.post(target + "/review", json={"revision": 4}).json()
    document = {key: reviewed[key] for key in studio.StudioDocument.model_fields}
    document["clips"][0]["gain_db"] = -2
    moved = client.put(url, json={"revision": 5, "label": "Adjusted dialogue gain", "document": document}).json()
    assert moved["clips"][0]["dialogue_review"] is None
    forged = {key: moved[key] for key in studio.StudioDocument.model_fields}
    forged["clips"][0]["dialogue_review"] = reviewed["clips"][0]["dialogue_review"]
    saved = client.put(url, json={"revision": 6, "label": "Imported edit", "document": forged}).json()
    assert saved["clips"][0]["dialogue_review"] is None

    delivery = complete(client, url, 7, "render")
    report = client.get(delivery["report_url"]).json()
    mix = client.get(delivery["url"]).content
    assert report["output_sha256"] == hashlib.sha256(mix).hexdigest()
    assert report["dialogue"][1]["source_sha256"] == original_assets[second["asset_id"]]["sha256"]
    assert report["dialogue"][0]["take"]["pcm_sha256"] == replacement["dialogue"]["take"]["pcm_sha256"]
    assert "Prima battuta corretta" not in str(report)
    bundle = client.get(complete(client, url, 7, "consolidate")["url"]).content
    imported = client.post(projects + "/from-package", files={"file": ("project.zip", bundle)})
    assert imported.status_code == 200, imported.text
    restored = imported.json()
    assert len(restored["clips"]) == 2
    asset = next(item for item in restored["assets"] if item["id"] == restored["clips"][0]["asset_id"])
    assert asset["dialogue"]["take"]["origin"] == "project_package"
    assert asset["dialogue"]["draft"]["turn"]["text"] == "Prima battuta corretta."
    assert restored["clips"][0]["dialogue_review"] is None

    undo = client.post(url + "/restore", json={"revision": 7, "target": 3}).json()
    assert undo["clips"][0]["asset_id"] == first["asset_id"]
    assert undo["clips"][0]["dialogue_review"]["revision"] == 3
