import hashlib
import io
import json
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.models.studio_effects import EffectRecipe
from app.services import project_studio as studio, studio_effect_synthesis as synthesis
from test_project_studio import complete, source_bytes


def test_effect_recipes_generate_reproducible_stereo_variations():
    for sound in synthesis.NAMES:
        recipe = EffectRecipe(sound=sound, duration=0.5)
        first = synthesis.generate(recipe, 15)
        assert first.shape == (24000, 2)
        assert first.dtype == np.int16
        assert np.any(first[:, 0] != first[:, 1])
        np.testing.assert_array_equal(first, synthesis.generate(recipe, 15))
        assert not np.array_equal(first, synthesis.generate(recipe, 16))
        assert np.max(np.abs(first)) < 32767


def test_effect_preview_compare_and_portable_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name": "Foley comparison"}).json()
    url = f"{projects}/{project['id']}"
    dry_asset = client.post(url + "/assets", files={"file": ("voice.wav", source_bytes())}).json()
    doc = {field: project[field] for field in studio.StudioDocument.model_fields}
    doc["clips"] = [{"id":"dry", "asset_id":dry_asset["id"], "track_id":"track-1", "out_point":1}]
    doc["markers"] = [{"time":0, "label":"Scene · Hall"}, {"time":0.8, "label":"Scene · Window"}]
    assert client.put(url, json={"revision":1, "label":"Set up scene", "document":doc}).status_code == 200
    request = {"revision":2, "start":0.1, "recipe":{"sound":"knock","duration":0.55,"intensity":70}, "seed":39}
    staged = client.post(url + "/effects/preview", json=request)
    same_recipe = client.post(url + "/effects/preview", json=request)
    assert staged.status_code == same_recipe.status_code == 200
    preview = staged.json()
    assert preview["effect"]["pcm_sha256"] == same_recipe.json()["effect"]["pcm_sha256"]
    waveform = client.get(preview["audio_url"]).content
    assert hashlib.sha256(waveform).hexdigest() == preview["effect"]["preview_sha256"]
    assert client.get(url).json()["revision"] == 2

    claim = {"revision":2, "preview_id":preview["preview_id"]}
    inserted = client.post(url + "/effects/apply", json=claim)
    assert inserted.status_code == 200, inserted.text
    result = inserted.json()
    assert result["revision"] == 3 and result["clips"][0]["id"] == "dry"
    clip = result["clips"][1]
    effect = next(item for item in result["assets"] if item["id"] == clip["asset_id"])
    assert effect["sha256"] == preview["effect"]["preview_sha256"]
    assert effect["sound_effect"]["project_id"] == project["id"]
    assert effect["sound_effect"]["scene"]["label"] == "Hall"
    assert client.post(url + "/effects/apply", json=claim).status_code == 409
    reviewed = client.post(f"{url}/effects/{clip['id']}/review", json={"revision":3}).json()
    assert reviewed["clips"][1]["effect_review"]["revision"] == 4

    rendered = complete(client, url, 4, "effect-comparison")
    evidence = client.get(rendered["report_url"]).json()
    without = client.get(rendered["without_url"]).content
    included = client.get(rendered["with_url"]).content
    assert evidence["revision"] == 4 and evidence["scene"]["label"] == "Hall"
    assert evidence["effects"][0]["review"]["source_sha256"] == effect["sha256"]
    assert evidence["variants"]["without"]["sha256"] == hashlib.sha256(without).hexdigest()
    assert evidence["variants"]["with"]["sha256"] == hashlib.sha256(included).hexdigest()
    a, rate_a = sf.read(io.BytesIO(without), dtype="int32")
    b, rate_b = sf.read(io.BytesIO(included), dtype="int32")
    assert a.shape == b.shape == (38400, 2) and rate_a == rate_b == 48000
    np.testing.assert_array_equal(a[:4800], b[:4800])
    np.testing.assert_array_equal(a[31200:], b[31200:])
    assert np.count_nonzero(a[4800:31200] != b[4800:31200])

    project_zip = client.get(complete(client, url, 4, "consolidate")["url"]).content
    restored = client.post(projects + "/from-package", files={"file":("effects.zip", project_zip)})
    assert restored.status_code == 200, restored.text
    imported = restored.json()
    assert imported["clips"][1]["effect_review"] is None
    assert imported["assets"][1]["sound_effect"]["origin"] == "project_package"
    assert imported["assets"][1]["sound_effect"]["project_id"] == project["id"]

    manifest_path = "AudioEnhancerMAX Project/Project.json"
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(project_zip)) as original, zipfile.ZipFile(changed, "w") as modified:
        manifest = json.loads(original.read(manifest_path))
        generated = next(asset["sound_effect"] for asset in manifest["assets"] if "sound_effect" in asset)
        generated["seed"] = 40
        recipe = EffectRecipe.model_validate(generated["recipe"])
        generated["recipe_sha256"] = synthesis.recipe_digest(recipe, 40)
        for name in original.namelist():
            modified.writestr(name, json.dumps(manifest) if name == manifest_path else original.read(name))
    broken = client.post(projects + "/from-package", files={"file":("bad-effects.zip", changed.getvalue())})
    assert broken.status_code == 422 and "does not reproduce" in broken.json()["detail"]

    doc = {field: reviewed[field] for field in studio.StudioDocument.model_fields}
    doc["clips"][1]["gain_db"] = -14
    changed = client.put(url, json={"revision":4, "label":"Adjust effect gain", "document":doc})
    assert changed.status_code == 200
    assert changed.json()["clips"][1]["effect_review"] is None
