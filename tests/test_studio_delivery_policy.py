"""Normal Studio paths for policy preflight, final checks and default exports."""
from hashlib import sha256
import time

from fastapi.testclient import TestClient

from app.main import app
from app.services import project_studio as studio, studio_file_identity
from tests.test_project_studio import source_bytes

POLICY = "studio-wave-archive-v1"


def _job(client, url, **body):
    response = client.post(url + "/jobs", json=body)
    assert response.status_code == 202, response.text
    job = response.json()
    for _ in range(120):
        current = client.get(f"{url}/jobs/{job['id']}").json()
        if current["status"] != "running":
            return job["id"], current
        time.sleep(0.02)
    raise AssertionError("Studio job timed out.")


def test_archive_policy_enforces_preflight_and_frozen_output(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18859))
    project = local.post("/api/studio/projects", json={"name":"Policy regression"}).json()
    url = f"/api/studio/projects/{project['id']}"
    settings = {"delivery_policy": POLICY, "format": "wav", "revision": 1}
    empty = local.post(url + "/delivery-preflight", json=settings)
    assert empty.status_code == 200 and empty.json()["result"] == "blocked"
    assert local.post(url + "/jobs", json={**settings,"kind":"render"}).status_code == 422
    asset = local.post(f"{url}/assets", files={"file":("tone.wav",source_bytes())}).json()
    document = {key:project[key] for key in studio.StudioDocument.model_fields}
    clip = {"id":"source-clip","asset_id":asset["id"],"track_id":"track-1","start":0,"out_point":1}
    document["clips"] = [clip]
    saved = local.put(url,json={"revision":1,"label":"Add tone","document":document})
    assert saved.status_code == 200
    settings["revision"] = saved.json()["revision"]

    preflight = local.post(url + "/delivery-preflight", json=settings).json()
    wrong_format = local.post(url + "/delivery-preflight", json={**settings,"format":"flac"})
    assert preflight["result"] == "pass"
    assert wrong_format.status_code == 200 and wrong_format.json()["result"] == "blocked"
    assert local.post(url + "/jobs", json={**settings,"format":"flac","kind":"render"}).status_code == 422
    assert local.post(url + "/jobs", json={**settings,"revision":1,"kind":"render"}).status_code == 409
    assert local.post(url + "/jobs", json={**settings,"kind":"preview"}).status_code == 422
    assert local.post(url + "/delivery-preflight", json=settings, headers={"Origin":"https://example.invalid"}).status_code == 403
    _, complete = _job(local,url,**settings,kind="render")
    assert complete["status"] == "complete", complete
    outcome = complete["result"]
    proof = local.get(outcome["report_url"]).json()["delivery_policy"]
    wav = local.get(outcome["url"]).content
    assert proof["preflight"] == preflight
    assert proof["delivery"]["result"] == "pass"
    assert set(rule["result"] for rule in proof["delivery"]["rules"]) == {"pass"}
    assert proof["output_sha256"] == sha256(wav).hexdigest()
    assert proof["delivery"]["policy_sha256"] == sha256(
        studio_file_identity.canonical(proof["delivery"]["policy"])
    ).hexdigest()

    document["clips"] = [{**clip,"id":f"overlap-{index}","gain_db":12} for index in range(6)]
    louder = local.put(url,json={"revision":settings["revision"],"label":"Overload","document":document})
    assert louder.status_code == 200
    settings["revision"] = louder.json()["revision"]
    identity, blocked = _job(local,url,**settings,kind="render")
    assert blocked["status"] == "error" and "no-mix-overload" in blocked["error"]
    assert local.get(f"{url}/jobs/{identity}/file").status_code == 404
    assert not (studio.project_path(project["id"])/"output"/f"{identity}.wav").exists()
    _, standard = _job(local,url,revision=settings["revision"],format="flac",kind="render")
    assert standard["status"] == "complete" and standard["result"]["extension"] == "flac"
