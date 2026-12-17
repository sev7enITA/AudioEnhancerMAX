import io
import json
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.services import dialogue, expressive_voice, project_studio as studio
from test_project_studio import complete


def test_continuity_scope_preserves_reference_and_verifies_portable_lineage(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))
    monkeypatch.setattr(expressive_voice, "continuity_available", lambda: True)

    def wave(step):
        return 0.1 * np.cos(np.arange(dialogue.RATE * 3, dtype=np.float32) * step)

    samples = []

    def independent(text, **_settings):
        return wave(0.06 + len(text) * 0.0001), dialogue.RATE, {
            "engine": "qwen3-voice-design", "execution": "local-metal",
        }

    def prompted(passages, voice_id, folder, seed):
        prompt, rate = sf.read(folder / "reference.wav", dtype="int16")
        assert rate == dialogue.RATE
        samples.append((dialogue._pcm_sha256(prompt), (folder / "reference.txt").read_text(), seed))
        return [(wave(0.08 + len(text) * 0.0001), rate) for text in passages], {
            "voice_id": voice_id, "engine": "qwen3-base-icl", "execution": "local-metal",
            "model_revision": expressive_voice.PAOLA_REVISION,
        }

    monkeypatch.setattr(dialogue, "_synthesize_passage", independent)
    monkeypatch.setattr(expressive_voice, "context_passages", prompted)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name": "Two scenes"}).json()
    url = f"{projects}/{project['id']}"
    scripts = ["[calm] Stable first voice.", "[calm] Stay here.", "[calm] The second scene begins.", "[calm] Follow that line."]
    turns = [{"text": text, "voice_id": "qwen3_en_host", "language": "en-GB"} for text in scripts]
    initial = client.post("/api/tts/dialogue", json={"turns": turns}).json()
    imported = client.post(url + "/dialogue", json={"revision": 1, "render_id": initial["render_id"], "turns": turns}).json()
    document = {key: imported[key] for key in studio.StudioDocument.model_fields}
    document["markers"] = [
        {"time": 0, "label": "Scene · Hall"},
        {"time": imported["clips"][2]["start"], "label": "Scene · Window"},
    ]
    state = client.put(url, json={"revision": 2, "label": "Set scenes", "document": document}).json()
    initial_clips = state["clips"]
    anchor = initial_clips[0]
    anchor_sha = state["assets"][0]["sha256"]
    choice = {"reference_clip_id": anchor["id"], "follow_scene": True}
    endpoint = lambda clip: f"{url}/dialogue/{clip['id']}"
    bad = client.post(endpoint(initial_clips[1]) + "/preview", json={
        "revision": 3, "turn": {**turns[1], "text": "[energetic] Different delivery."}, "continuity": choice,
    })
    assert bad.status_code == 422 and not samples

    for index in range(1, 4):
        path = endpoint(initial_clips[index])
        rendered = client.post(path + "/preview", json={
            "revision": state["revision"], "turn": turns[index], "continuity": choice,
        })
        assert rendered.status_code == 200, rendered.text
        result = rendered.json()
        context = result["continuity"]
        assert context["scene"]["label"] == ("Hall" if index == 1 else "Window")
        assert context["reference"]["source_sha256"] == anchor_sha
        assert context["conditioning_pcm_sha256"] == samples[-1][0]
        if index < 3:
            assert context["prior_turn"] is None
            assert samples[-1][1] == "Stable first voice."
        else:
            assert context["prior_turn"]["clip_id"] == initial_clips[2]["id"]
            assert samples[-1][1] == "Stable first voice. The second scene begins."
        receipt = client.post(path + "/apply", json={"revision": state["revision"], "render_id": result["render_id"]})
        assert receipt.status_code == 200, receipt.text
        state = receipt.json()
        assert state["clips"][0] == anchor
        assert state["clips"][index + 1:] == initial_clips[index + 1:]

    revision = state["revision"]
    assert len(samples) == 3
    export = complete(client, url, revision, "render")
    report = client.get(export["report_url"]).json()
    assert report["dialogue"][-1]["take"]["continuity"]["prior_turn"]["clip_id"] == initial_clips[2]["id"]
    assert "Stable first voice." not in json.dumps(report)
    bundle = client.get(complete(client, url, revision, "consolidate")["url"]).content
    restored = client.post(projects + "/from-package", files={"file": ("scenes.zip", bundle)})
    assert restored.status_code == 200, restored.text
    project_file = "AudioEnhancerMAX Project/Project.json"
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(bundle)) as good, zipfile.ZipFile(changed, "w") as bad_package:
        manifest = json.loads(good.read(project_file))
        last = next(item for item in manifest["assets"] if item["id"] == state["clips"][3]["asset_id"])
        last["dialogue"]["take"]["continuity"]["conditioning_pcm_sha256"] = "0" * 64
        for name in good.namelist():
            bad_package.writestr(name, json.dumps(manifest) if name == project_file else good.read(name))
    broken = client.post(projects + "/from-package", files={"file": ("scenes.zip", changed.getvalue())})
    assert broken.status_code == 422, broken.text
    assert "voice context differs" in broken.json()["detail"]
