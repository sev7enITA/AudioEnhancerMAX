"""Round-trip the signed Studio WAV and its minimized generated-audio map."""
import hashlib
import io
import time

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from app.main import app
from app.services import content_credentials, project_studio as studio
from tests.test_content_credentials import signing_identity, wav_bytes


def completed(client, root, request, status="complete"):
    response = client.post(root + "/jobs", json=request)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    for _ in range(120):
        job = client.get(f"{root}/jobs/{job_id}").json()
        if job["status"] != "running":
            assert job["status"] == status, job
            return job
        time.sleep(0.03)
    pytest.fail("Studio render did not finish.")


def test_signed_mix_has_generated_map_and_caption_hash(tmp_path, monkeypatch, signing_identity):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18862))
    project = client.post("/api/studio/projects", json={"name":"private-title-f10"}).json()
    root = f"/api/studio/projects/{project['id']}"
    asset = client.post(root + "/assets", files={"file":("private-source-f10.wav",wav_bytes())}).json()
    document = {key:project[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = [{"id":"dry","asset_id":asset["id"],"track_id":"track-1","out_point":1}]
    document["captions"] = [{"id":"caption-1","start":0.1,"end":0.4,"text":"private-caption-f10"}]
    saved = client.put(root,json={"revision":1,"document":document,"label":"Add source"})
    assert saved.status_code == 200, saved.text
    effect = client.post(root+"/effects/preview",json={
        "revision":2,"start":0.2,"seed":3,"recipe":{"sound":"knock","duration":0.5},
    })
    assert effect.status_code == 200, effect.text
    applied = client.post(root+"/effects/apply",json={"revision":2,"preview_id":effect.json()["preview_id"]})
    assert applied.status_code == 200, applied.text
    revision = applied.json()["revision"]
    render = completed(client, root, {"revision":revision,"kind":"render","format":"wav"})
    source = render["result"]
    signed = completed(client, root, {"revision":revision,"kind":"signed-studio-wav","render_job_id":render["id"]})
    response = client.get(signed["result"]["url"])
    assert response.status_code == 200, response.text
    proof = client.get(signed["result"]["report_url"]).json()
    assert proof["validation"]["status"] == "valid"
    assert proof["validation"]["timestamp_trusted"] is False
    assert proof["validation"]["ingredient_count"] == 2
    assert {"c2pa.created","c2pa.placed"}.issubset(proof["validation"]["actions"])
    assert proof["assertion"]["processing_report_sha256"] == source["report_sha256"]
    assert proof["assertion"]["unsigned_render_sha256"] == source["sha256"]
    assert proof["assertion"]["generated_intervals"] == [
        {"first_frame":9600,"end_frame_exclusive":33600,"role":"generated-sound-effect","evidence_origin":"local-studio-receipt"}
    ]
    text = client.get(f"{root}/captions/vtt",params={"revision":revision})
    assert proof["assertion"]["captions"]["sha256"] == hashlib.sha256(text.content).hexdigest()
    assert proof["output_sha256"] == hashlib.sha256(response.content).hexdigest()
    with content_credentials._sdk().Reader("audio/wav",io.BytesIO(response.content)) as reader:
        assert all(value not in reader.json() for value in ("private-title-f10","private-source-f10","private-caption-f10"))
        assert all(item["relationship"] == "componentOf" for item in reader.get_active_manifest()["ingredients"])
    before, sample_rate = sf.read(io.BytesIO(client.get(source["url"]).content),dtype="int32")
    after, signed_rate = sf.read(io.BytesIO(response.content),dtype="int32")
    assert signed_rate == sample_rate
    np.testing.assert_array_equal(before,after)
    failed = client.post(root+"/jobs",json={"revision":revision-1,"kind":"signed-studio-wav","render_job_id":render["id"]})
    assert failed.status_code == 409
    report_path = studio.project_path(project["id"])/"output"/f"{render['id']}.json"
    report_path.write_text("{}")
    blocked = completed(client,root,{"revision":revision,"kind":"signed-studio-wav","render_job_id":render["id"]},"error")
    assert "report no longer matches" in blocked["error"]
