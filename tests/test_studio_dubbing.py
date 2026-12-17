from hashlib import sha256
import io
import time

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.services import dialogue, project_studio as studio, studio_dubbing, tts
from test_project_studio import complete


def test_calm_voice_filter_is_stable_at_the_macos_compact_voice_rate():
    rate = 22050
    speech_band = (0.12 * np.sin(2 * np.pi * 440 * np.arange(rate) / rate)).astype(np.float32)
    filtered = tts._apply_warmth(speech_band, rate, style="calm")
    assert 0.03 < np.std(filtered) < 0.1
    assert np.max(np.abs(filtered)) < 0.2


def test_dubbing_keeps_slots_effects_and_revision_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))
    voice = {"id": "test-en", "name": "English", "language": "en-US", "engine": "macos"}
    monkeypatch.setattr(studio_dubbing, "selected_voices", lambda: {voice["id"]: voice})
    monkeypatch.setattr(studio_dubbing, "translate_lines",
                        lambda source, target, lines: ["Automatic test translation."])
    monkeypatch.setattr(studio_dubbing.platform, "mac_ver", lambda: ("26.0", (), ""))

    def synthesize(text, **settings):
        count = round((0.55 if text == "Shorter line." else 1.2) * dialogue.RATE)
        signal = 0.1 * np.sin(np.arange(count) * (0.08 if settings.get("offline") else 0.1))
        return signal, dialogue.RATE, {"engine": "test", "execution": "local-cpu"}

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    monkeypatch.setattr(tts, "_synthesize_passage", synthesize)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name":"Dubbed scene"}).json()
    url = f"{projects}/{project['id']}"
    turns = [{"text":"[calm] Ecco la battuta.", "language":"it-IT", "voice_id":"it"}]
    original = client.post("/api/tts/dialogue", json={"turns":turns}).json()
    added = client.post(url + "/dialogue", json={"revision":1, "render_id":original["render_id"], "turns":turns}).json()
    document = {key: added[key] for key in studio.StudioDocument.model_fields}
    turn = document["clips"][0]
    turn.update(start=0.25, in_point=0.1, out_point=0.9, fade_in=0.05, gain_db=-2)
    document["markers"] = [{"time":0, "label":"Scene · Hall"}, {"time":1.5, "label":"Scene · Exit"}]
    changed = client.put(url, json={"revision":2, "label":"Trim original", "document":document})
    assert changed.status_code == 200, changed.text
    effect_request = {"revision":3, "start":0, "recipe":{"sound":"rain", "duration":2}, "seed":7}
    effect = client.post(url + "/effects/preview", json=effect_request).json()
    with_effect = client.post(url + "/effects/apply", json={"revision":3, "preview_id":effect["preview_id"]}).json()
    revision = with_effect["revision"]
    effect_clip = next(item for item in with_effect["clips"] if item["id"] != turn["id"])
    suggestion = client.post(url + "/dubbing/translate",
                             json={"revision":revision, "scene_start":0, "language":"en"}).json()
    assert suggestion["lines"][turn["id"]] == "[calm] Automatic test translation."

    def preview(text):
        response = client.post(url + "/jobs", json={
            "revision":revision, "kind":"dubbing-comparison", "dubbing":{
                "language":"en", "suggestion_id":suggestion["suggestion_id"], "turns":[{
                    "clip_id":turn["id"], "turn":{"text":text, "voice_id":voice["id"], "language":voice["language"]}
                }]
            }
        })
        assert response.status_code == 202, response.text
        target = url + "/jobs/" + response.json()["id"]
        for _ in range(100):
            job = client.get(target).json()
            if job["status"] != "running":
                return job
            time.sleep(0.02)
        raise AssertionError("Dubbing job did not finish")

    too_long = preview("An overly long translated take.")
    assert too_long["status"] == "error" and "Shorten the localized line" in too_long["error"]
    assert client.get(url).json()["revision"] == revision
    rendered = preview("Shorter line.")
    assert rendered["status"] == "complete", rendered
    result = rendered["result"]
    report = client.get(result["report_url"]).json()
    proof = report["dubbed_turns"][0]["take"]["dubbing"]
    original_wav = client.get(result["original_url"]).content
    dubbed_wav = client.get(result["dubbed_url"]).content
    assert proof["source_offset_frames"] == 2400
    assert proof["script_origin"] == "edited_local_translation"
    assert proof["comparison_id"] == result["preview_id"]
    assert proof["start_frame"] == 12000 and proof["end_frame"] == 50400
    assert report["effects"][0]["clip_id"] == report["shared_clips"][0]["clip"]["id"] == effect_clip["id"]
    assert report["variants"]["dubbed"]["sha256"] == sha256(dubbed_wav).hexdigest()
    a, _ = sf.read(io.BytesIO(original_wav), dtype="int32")
    b, _ = sf.read(io.BytesIO(dubbed_wav), dtype="int32")
    assert a.shape == b.shape == (72000, 2)
    np.testing.assert_array_equal(a[:12000], b[:12000])
    np.testing.assert_array_equal(a[50400:], b[50400:])
    assert np.any(a[12000:50400] != b[12000:50400])

    body = {"revision":revision, "preview_id":result["preview_id"]}
    preview_file = studio.project_path(project["id"]) / "output" / f"{result['preview_id']}-dubbed.wav"
    preview_file.write_bytes(b"changed")
    assert client.post(url + "/dubbing/apply", json=body).status_code == 422
    preview_file.write_bytes(dubbed_wav)
    applied = client.post(url + "/dubbing/apply", json=body)
    assert applied.status_code == 200, applied.text
    replacement = next(item for item in applied.json()["clips"] if item["id"] == turn["id"])
    assert {k:v for k,v in replacement.items() if k != "asset_id"} == {k:v for k,v in turn.items() if k != "asset_id"}
    assert effect_clip in applied.json()["clips"]
    assert client.post(url + "/dubbing/apply", json=body).status_code == 409
    pack = client.get(complete(client, url, revision + 1, "consolidate")["url"]).content
    reopened = client.post(projects + "/from-package", files={"file":("dubbed.zip", pack)})
    assert reopened.status_code == 200, reopened.text
    assert proof in [asset["dialogue"]["take"]["dubbing"] for asset in reopened.json()["assets"] if asset.get("dialogue")]
    restored = client.post(url + "/navigate", json={"revision":revision + 1, "direction":"undo"}).json()
    assert turn in restored["clips"]
