"""Verify redaction in Studio's normal local export path."""
from hashlib import sha256
import io
import struct
import time
from urllib.parse import urlparse

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.services import project_studio as studio, studio_redaction


def _complete(client, url, revision, kind, **settings):
    submitted = client.post(f"{url}/jobs", json={"revision": revision, "kind": kind, **settings})
    assert submitted.status_code == 202, submitted.text
    for _ in range(120):
        status = client.get(f"{url}/jobs/{submitted.json()['id']}").json()
        if status["status"] != "running":
            assert status["status"] == "complete", status
            return status["result"]
        time.sleep(0.02)
    raise AssertionError("Studio job timed out.")


def test_redacted_export_verifies_silence_and_excludes_project_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18839))
    root = "/api/studio/projects"
    marker = b"private-synthetic-project-token"
    project = local.post(root, json={"name": marker.decode()}).json()
    url = f"{root}/{project['id']}"
    captured = io.BytesIO()
    source = (0.25 * np.sin(np.arange(studio.RATE) * 0.075)).astype(np.float32)
    sf.write(captured, source, studio.RATE, subtype="PCM_24", format="WAV")
    tags = b"INFOISBJ" + struct.pack("<I", len(marker)) + marker + bytes(len(marker) % 2)
    extra = b"LIST" + struct.pack("<I", len(tags)) + tags
    initial = bytearray(captured.getvalue() + extra)
    initial[4:8] = struct.pack("<I", len(initial) - 8)
    asset_response = local.post(f"{url}/assets", files={"file": (marker.decode() + ".wav", bytes(initial))})
    assert asset_response.status_code == 200, asset_response.text
    asset = asset_response.json()
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = [{"id":"source-clip","asset_id":asset["id"],"track_id":"track-1","start":0,"out_point":1}]
    updated = local.put(url, json={"revision":project["revision"],"document":document,"label":"Add private test clip"})
    assert updated.status_code == 200, updated.text
    revision = updated.json()["revision"]

    redaction = {"ranges": [
        {"first_frame": 12000, "end_frame_exclusive": 16001},
        {"first_frame": 4001, "end_frame_exclusive": 19000},
        {"first_frame": 30000, "end_frame_exclusive": 31000},
    ]}
    rejected = local.post(f"{url}/jobs", json={"revision":revision,"kind":"redacted-delivery",
        "redaction":{"ranges":[{"first_frame":0,"end_frame_exclusive":studio.RATE + 1}]}})
    assert rejected.status_code == 422
    stale = local.post(f"{url}/jobs", json={"revision":1,"kind":"redacted-delivery","redaction":redaction})
    assert stale.status_code == 409

    regular = _complete(local, url, revision, "render")
    result = _complete(local, url, revision, "redacted-delivery", redaction=redaction)
    wave = local.get(result["url"])
    assert wave.status_code == 200
    assert wave.headers["cache-control"] == "no-store"
    assert marker not in wave.content and b"LIST" not in wave.content[:44]
    assert len(wave.content) == 44 + 6 * studio.RATE
    assert result["sha256"] == sha256(wave.content).hexdigest()
    a, _ = sf.read(io.BytesIO(local.get(regular["url"]).content), dtype="int32")
    b, rate = sf.read(io.BytesIO(wave.content), dtype="int32")
    selected = np.zeros(studio.RATE, dtype=bool)
    selected[4001:19000] = True
    selected[30000:31000] = True
    assert rate == studio.RATE and np.array_equal(a[~selected], b[~selected])
    assert np.any(a[selected]) and not np.any(b[selected])

    public = local.get(result["report_url"])
    private = local.get(result["internal_report_url"])
    assert set(public.json()) == {"schema", "audio", "checks", "review_status"}
    assert project["id"] not in public.text and asset["id"] not in public.text
    assert marker not in public.content and marker not in private.content
    assert public.json() == private.json()["delivery"]
    assert private.json()["intervals"] == [{"first_frame":4001,"end_frame_exclusive":19000},
                                          {"first_frame":30000,"end_frame_exclusive":31000}]
    assert private.json()["sources"][asset["id"]]["original_sha256"] == sha256(initial).hexdigest()
    assert local.get(f"{url}/assets/{asset['id']}/media?original=true").content == initial
    assert local.get(url).json()["revision"] == revision
    assert local.get(result["internal_report_url"], headers={"Origin":"https://example.invalid"}).status_code == 403
    assert local.get(urlparse(result["url"]).path + "?detail=internal").status_code == 404

    modified = tmp_path / "altered.wav"
    modified.write_bytes(wave.content + b"hidden-extra-data")
    with np.testing.assert_raises_regex(ValueError, "trailing data"):
        studio_redaction.verify_wav(modified, studio.RATE, [(4001, 19000)])
    changed = bytearray(wave.content)
    changed[44 + 4001 * 6] = 1
    modified.write_bytes(changed)
    with np.testing.assert_raises_regex(ValueError, "nonzero audio"):
        studio_redaction.verify_wav(modified, studio.RATE, [(4001, 19000)])
