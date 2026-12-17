import hashlib

import numpy as np
from fastapi.testclient import TestClient

from app.main import app
from app.models.schemas import DialogueTurn
from app.services import dialogue, dialogue_pronunciation, ipa_voice, project_studio as studio
from test_project_studio import complete


def test_ipa_spans_resolve_scope_and_preserve_original_spelling():
    turn = DialogueTurn(text="\U0001f600 id Novera and Noverana.", voice_id="macos-ipa_it_alice", language="it")
    steps, _ = dialogue.draft_plan(
        turn, "id = abc\nNovera = Alias",
        "Novera = /noˈvera/\nit | Novera = /noˈvɛra/\nit-IT | Novera = [ˈnɔvera]",
    )
    speech = steps[0][1]
    assert speech["text"] == "\U0001f600 abc Novera and Noverana."
    assert speech["ipa"] == [{
        "start":7, "length":6, "ipa":"ˈnɔvera", "locale":"it-it",
        "term_sha256":dialogue_pronunciation.digest("Novera"),
    }]
    assert dialogue_pronunciation.evidence(steps)["matches"] == 1


def test_ipa_dialogue_and_studio_reject_mismatch_and_preserve_review(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))
    calls = []

    def native(part, voice, _style):
        calls.append(part)
        factor = 0.057 if isinstance(part, dict) else 0.06
        pcm = np.sin(np.arange(24000, dtype=np.float32) * factor) * 0.14
        return pcm, 24000, {"engine":ipa_voice.ENGINE, "voice_id":voice, "execution":"local-cpu"}

    monkeypatch.setattr(ipa_voice, "synthesize", native)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    turns = [{"text":"Il nome è Novera.", "voice_id":"macos-ipa_it_alice", "language":"it-IT"}]
    dictionary = "it-IT | Novera = /ˈnɔvera/\nen-US | Novera = /ˈnoʊvəɹə/"
    request = {"turns":turns, "pronunciation_ipa":dictionary}
    denied = client.post("/api/tts/dialogue", json={**request, "turns":[{**turns[0], "voice_id":"qwen3_it_narrator"}]})
    assert denied.status_code == 422 and not calls
    assert "Choose a local macOS IPA voice" in denied.json()["detail"]
    assert client.post("/api/tts/dialogue", json={**request, "pronunciation_ipa":"Novera = invalid"}).status_code == 422
    rendered = client.post("/api/tts/dialogue", json=request)
    assert rendered.status_code == 200 and rendered.json()["ipa_matches"] == 1
    assert calls[0]["ipa"][0]["ipa"] == "ˈnɔvera"
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name":"IPA audition"}).json()
    path = f"{projects}/{project['id']}"
    asset_request = {**request, "revision":1, "render_id":rendered.json()["render_id"]}
    changed = client.post(path + "/dialogue", json={**asset_request, "pronunciation_ipa":"Novera = /noˈvera/"})
    assert changed.status_code == 422
    inserted = client.post(path + "/dialogue", json=asset_request)
    assert inserted.status_code == 200, inserted.text
    state = inserted.json()
    clip = state["clips"][0]
    endpoint = f"{path}/dialogue/{clip['id']}"
    saved = client.post(endpoint + "/review", json={"revision":2}).json()
    assert saved["clips"][0]["dialogue_review"] is not None
    preview = client.post(endpoint + "/preview", json={
        "revision":3, "turn":turns[0], "pronunciation_ipa":"Novera = /noˈvera/",
    })
    assert preview.status_code == 200 and preview.json()["ipa_matches"] == 1
    applied = client.post(endpoint + "/apply", json={"revision":3, "render_id":preview.json()["render_id"]})
    assert applied.status_code == 200, applied.text
    revised = applied.json()
    assert revised["clips"][0]["dialogue_review"] is None
    proof = revised["assets"][-1]["dialogue"]["take"]["pronunciation"]
    assert proof["rules"][0]["ipa_sha256"] == hashlib.sha256("noˈvera".encode()).hexdigest()

    exported = complete(client, path, 4, "render")
    report = client.get(exported["report_url"]).json()
    assert report["dialogue"][0]["take"]["pronunciation"] == proof
    assert "Novera" not in str(report)
    bundle = client.get(complete(client, path, 4, "consolidate")["url"]).content
    restored = client.post(projects + "/from-package", files={"file":("ipa.zip", bundle)})
    assert restored.status_code == 200, restored.text
    assert restored.json()["assets"][-1]["dialogue"]["draft"]["pronunciation_ipa"] == "Novera = /noˈvera/"
