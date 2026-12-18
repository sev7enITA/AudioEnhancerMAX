import json

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.services import dialogue, dialogue_governance, project_studio as studio
from app.utils import audio_io


def test_decisions_follow_exact_dialogue_and_studio_clips(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_io, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue_governance, "DATA_DIR", tmp_path)

    def synthesis(text, **settings):
        pcm = (0.18 * np.sin(np.arange(28800) / 30)).astype(np.float32)
        metadata = {"engine": "test-runtime", "model": "fixture-local-voice", "model_revision": "model-r9",
                    "engine_version": "runtime-2", "execution": "local-cpu"}
        return pcm, 24000, metadata

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesis)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    secret = "PRIVATE-CLIP-SCRIPT-TEST"
    declared = {"reference": "fixture-voice-terms", "scope": "local-review"}
    turns = [{"text": secret, "voice_id": "test-one", "voice_license": declared},
             {"text": "Private review line two.", "voice_id": "test-two"}]
    rendered = client.post("/api/tts/dialogue", json={"turns": turns})
    assert rendered.status_code == 200, rendered.text
    result = rendered.json()
    endpoint = result["governance_url"]
    assert client.get(endpoint, headers={"Origin": "https://example.net"}).status_code == 403
    response = client.get(endpoint)
    assert response.status_code == 200, response.text
    assert secret not in response.text
    session = response.json()
    assert session["session_id"] == result["render_id"]
    assert session["turns"][0]["model"]["revision"] == "model-r9"
    assert session["turns"][0]["model"]["runtime_version"] == "runtime-2"
    assert session["turns"][0]["voice_license"] == {"status": "operator-declared", **declared}
    assert session["turns"][1]["voice_license"] == {"status": "unrecorded"}
    assert all(item["latest_decision"] is None for item in session["turns"])
    first, second = [record["provenance"]["binding_sha256"] for record in session["turns"]]
    assert first != second
    assert client.post(endpoint + "/1", json={"decision": "approved", "binding_sha256": second}).status_code == 409
    accepted = client.post(endpoint + "/1", json={"decision": "approved", "binding_sha256": first})
    assert accepted.status_code == 200, accepted.text
    previous = accepted.json()["turns"][0]["latest_decision"]["event_sha256"]
    assert client.post(endpoint + "/1", json={"decision": "rejected", "binding_sha256": first}).status_code == 409
    rejected = client.post(endpoint + "/1", json={"decision": "rejected", "binding_sha256": first,
                                                  "expected_event_sha256": previous})
    assert rejected.status_code == 200, rejected.text
    events = rejected.json()["turns"][0]["decisions"]
    assert [row["decision"] for row in events] == ["approved", "rejected"]
    assert events[1]["preceding_sha256"] == events[0]["event_sha256"]
    assert rejected.json()["turns"][1]["decisions"] == []

    rerendered = client.post("/api/tts/dialogue", json={"turns": turns, "previous_render_id": result["render_id"],
                                                       "regenerate_turn": 1})
    assert rerendered.status_code == 200, rerendered.text
    again = client.get(rerendered.json()["governance_url"]).json()
    assert again["turns"][0]["provenance"]["origin_render_id"] == result["render_id"]
    assert again["turns"][0]["latest_decision"] is None

    projects = "/api/studio/projects"
    project = client.post(projects, json={"name": "Governed Studio dialogue"}).json()
    url = f"{projects}/{project['id']}"
    wrong_terms = [{**turns[0], "voice_license": {**declared, "scope": "distribution"}}, turns[1]]
    assert client.post(url + "/dialogue", json={"revision": 1, "render_id": result["render_id"],
                                               "turns": wrong_terms}).status_code == 422
    imported = client.post(url + "/dialogue", json={"revision": 1, "render_id": result["render_id"], "turns": turns})
    assert imported.status_code == 200, imported.text
    loaded = imported.json()
    left = loaded["clips"][0]
    governance = url + "/ai-governance"
    report = client.get(governance).json()
    assert secret not in json.dumps(report)
    assert report["session_ids"] == [result["render_id"]]
    first_clip, second_clip = report["clips"]
    assert first_clip["upstream_dialogue_decision"]["decision"] == "rejected"
    assert first_clip["studio_decision"] is None
    assert second_clip["studio_decision"] is None
    review = f"{url}/dialogue/{left['id']}/review"
    rejected = client.post(review, json={"revision": loaded["revision"], "decision": "rejected"})
    assert rejected.status_code == 200, rejected.text
    approved = client.post(review, json={"revision": rejected.json()["revision"], "decision": "approved"})
    assert approved.status_code == 200, approved.text
    project = approved.json()
    recorded = client.get(governance).json()["clips"][0]
    assert [entry["decision"] for entry in recorded["studio_decision_history"]] == ["rejected", "approved"]
    assert recorded["studio_decision"]["decision"] == "approved"
    assert recorded["studio_decision"]["binding_sha256"]
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"][0]["gain_db"] = -3
    saved = client.put(url, json={"revision": project["revision"], "label": "Changed clip gain", "document": document})
    assert saved.status_code == 200, saved.text
    history = client.get(governance).json()["clips"][0]
    assert history["studio_decision"] is None
    assert len(history["studio_decision_history"]) == 2
    assert history["upstream_dialogue_decision"]["decision"] == "rejected"
    snapshot = studio.get_project(project["id"])
    package = tmp_path / "Governed Studio.zip"
    studio.consolidate(snapshot, package, lambda _: None)
    copied = client.post(projects + "/from-package", files={"file": (package.name, package.read_bytes())})
    assert copied.status_code == 200, copied.text
    package_report = client.get(f"{projects}/{copied.json()['id']}/ai-governance").json()
    assert package_report["clips"][0]["source_origin"] == "project_package"
    assert package_report["clips"][0]["voice_license"]["reference"] == declared["reference"]
    assert package_report["clips"][0]["upstream_dialogue_decision"]["decision"] == "rejected"
    assert package_report["clips"][0]["studio_decision_history"] == []


def test_legacy_ipa_voice_identifier_is_not_a_model_id():
    evidence = dialogue_governance.model_evidence({
        "engine": "macos-ipa", "engine_version": "27.3",
        "model": "com.apple.voice.compact.it-IT.Alice",
        "execution": "local-cpu",
    })
    assert evidence["identifier"] is None
    assert evidence["status"] == "not-exposed"
    assert evidence["runtime_version"] == "27.3"
