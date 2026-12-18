from hashlib import sha256
from io import BytesIO
import json
import time
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi.testclient import TestClient
import numpy as np
import pytest
import soundfile as sf

from app.main import app
from app.services import project_studio as studio, studio_listening_package
from app.services.studio_comparison import PCM24_SCALE


def upload(client, url, audio):
    buffer = BytesIO()
    sf.write(buffer, audio, studio.RATE, format="WAV", subtype="PCM_24")
    response = client.post(url + "/assets", files={"file": ("comparison.wav", buffer.getvalue())})
    assert response.status_code == 200, response.text
    return response.json()


def save(client, url, previous, label, tracks, clips):
    document = {key: previous[key] for key in studio.StudioDocument.model_fields}
    doc = dict(document, clips=clips, tracks=tracks)
    response = client.put(url, json={"revision": previous["revision"], "label": label, "document": doc})
    assert response.status_code == 200, response.text
    return response.json()


def render(client, url, request):
    started = client.post(url + "/jobs", json=request)
    assert started.status_code == 202, started.text
    job = f"{url}/jobs/{started.json()['id']}"
    for _ in range(250):
        current = client.get(job).json()
        if current["status"] != "running":
            assert current["status"] == "complete", current
            return job, current["result"]
        time.sleep(0.01)
    raise AssertionError("Studio comparison did not complete")


def read_triplet(client, result):
    report = client.get(result["report_url"])
    assert report.headers["cache-control"] == "no-store"
    evidence = report.json()
    tracks = []
    for name in ("original", "revision", "residual"):
        saved = client.get(result["urls"][name])
        assert saved.headers["content-type"] == "audio/wav"
        assert sha256(saved.content).hexdigest() == evidence["files"][name]["sha256"]
        with sf.SoundFile(BytesIO(saved.content)) as source:
            assert source.subtype == "PCM_24"
            assert source.samplerate == studio.RATE
            tracks.append(source.read(dtype="int32", always_2d=True) >> 8)
    assert np.array_equal(tracks[0], tracks[1] + tracks[2])
    return tracks, evidence


def test_comparison_matches_timeline_samples_with_effect_state(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    project = client.post(projects, json={"name": "Sample aligned comparison"}).json()
    url = f"{projects}/{project['id']}"
    t = np.arange(studio.RATE * 3) / studio.RATE
    waveform = np.column_stack((0.3 * np.sin(500 * t), 0.19 * np.sin(7730 * t)))
    asset = upload(client, url, waveform)
    clip = {"id": "test-clip", "asset_id": asset["id"], "track_id": "track-1", "start": 0.12, "out_point": 2.7,
            "clarity": 24, "warmth": 16, "echo": 20, "ratio": 2, "threshold_db": -30}
    original = save(client, url, project, "Original arrangement", project["tracks"], [clip])
    revision = save(client, url, original, "Muted track", [{**original["tracks"][0], "muted": True}], [clip])
    selection = {"original_revision": original["revision"], "start": 1.525125, "end": 2.411, "channel": "right"}
    request = {"kind": "revision-comparison", "revision": revision["revision"], "comparison": selection}
    assert client.post(url + "/jobs", json=request, headers={"Origin": "https://example.net"}).status_code == 403
    assert client.post(url + "/jobs", json={**request, "comparison": {**selection, "end": 99}}).status_code == 422
    assert client.post(url + "/jobs", json={**request, "comparison": {
        **selection, "original_revision": revision["revision"]}}).status_code == 422
    job, result = render(client, url, request)
    assert client.get(job + "/file?variant=with").status_code == 404
    assert client.get(job + "/file", headers={"Origin": "https://example.net"}).status_code == 403
    tracks, evidence = read_triplet(client, result)
    first, last = (round(t * studio.RATE) for t in (selection["start"], selection["end"]))
    assert (evidence["first_frame"], evidence["end_frame_exclusive"]) == (first, last)
    assert (evidence["common_gain"], evidence["channel_count"], evidence["reconstruction_max_lsb"]) == (1, 1, 0)
    assert evidence["review_status"] == "unreviewed"
    assert evidence["original"]["sources"][asset["id"]]["original_sha256"] == asset["sha256"]
    assert evidence["revision"]["sources"] == {}
    full = np.concatenate([mix for mix, _ in studio.mix_blocks(original)])
    expected = np.rint(full[first:last, 1:2].astype(np.float64) * PCM24_SCALE).astype(np.int32)
    assert np.array_equal(tracks[0], expected)
    assert not tracks[1].any()
    report = client.get(result["report_url"])
    decision = {"reviewer": "QA listener", "decision": "needs-work",
                "comparison_sha256": sha256(report.content).hexdigest()}
    review_url = result["review_url"]
    assert client.post(review_url, json=decision, headers={"Origin": "https://example.net"}).status_code == 403
    assert client.post(review_url, json={**decision, "comparison_sha256": "0"*64}).status_code == 409
    assert client.get(review_url).status_code == 404
    signed = client.post(review_url, json=decision)
    assert signed.status_code == 200 and signed.headers["cache-control"] == "no-store"
    envelope = signed.json()
    claim = envelope["claim"]
    payload = json.dumps([envelope["schema"], claim], sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode()
    public = bytes.fromhex(envelope["signature"]["public_key"])
    Ed25519PublicKey.from_public_bytes(public).verify(bytes.fromhex(envelope["signature"]["value"]), payload)
    assert envelope["signature"]["fingerprint"] == sha256(public).hexdigest()
    assert claim["reviewer_identity"] == "self-declared" and claim["decision"] == "needs-work"
    assert claim["comparison_sha256"] == decision["comparison_sha256"]
    assert (claim["original_revision"], claim["revision"]) == (2, 3)
    assert claim["audio_sha256"] == {key: item["sha256"] for key, item in evidence["files"].items()}
    assert (claim["first_frame"], claim["end_frame_exclusive"]) == (first, last)
    package_url = review_url + "?bundle=true"
    assert client.get(package_url, headers={"Origin": "https://example.net"}).status_code == 403
    package = client.get(package_url)
    assert package.status_code == 200 and package.headers["content-type"] == "application/zip"
    path = tmp_path / "listening-evidence.zip"
    path.write_bytes(package.content)
    with ZipFile(path) as archive:
        assert set(archive.namelist()) == set(studio_listening_package.MEMBERS)
        assert archive.read("report.json") == report.content
        assert json.loads(archive.read("listening-decision.json")) == envelope
        contents = {name: archive.read(name) for name in archive.namelist()}
    fingerprint = envelope["signature"]["fingerprint"]
    assert studio_listening_package.verify_package(path)["key_trust"] == "unconfirmed"
    assert studio_listening_package.verify_package(path, fingerprint)["key_trust"] == "expected-key-matched"
    assert studio_listening_package.verify_package(path, "0" * 64)["key_trust"] == "expected-key-mismatch"
    with ZipFile(path, "w") as archive:
        contents["residual.wav"] = contents["residual.wav"][:-1] + bytes([contents["residual.wav"][-1] ^ 1])
        for name, content in contents.items():
            archive.writestr(name, content)
    with pytest.raises(ValueError, match="residual WAV"):
        studio_listening_package.verify_package(path, fingerprint)
    assert client.get(review_url).json() == envelope
    assert client.post(review_url, json=decision).json() == envelope
    assert client.post(review_url, json={**decision, "decision": "revision-accepted"}).status_code == 409
    assert client.get(result["report_url"]).content == report.content
    assert client.get(url).json() == revision
    rendered = studio.project_path(project["id"]) / "output" / f"{result['comparison_id']}-comparison"
    wav = rendered / "residual.wav"
    samples = wav.read_bytes()
    wav.write_bytes(samples[:-1] + bytes([samples[-1] ^ 1]))
    assert client.post(review_url, json=decision).status_code == 409


def test_comparison_shares_headroom_between_loud_opposite_revisions(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    project = client.post("/api/studio/projects", json={"name": "Shared headroom"}).json()
    url = f"/api/studio/projects/{project['id']}"
    audio = np.full((4800, 2), 0.75)
    a, b = [upload(client, url, value) for value in (audio, -audio)]
    clip = {"id": "same-range", "asset_id": a["id"], "track_id": "track-1", "start": 0, "out_point": .10}
    original = save(client, url, project, "Positive", project["tracks"], [clip])
    revision = save(client, url, original, "Negative", original["tracks"], [{**clip, "asset_id": b["id"]}])
    parameters = {"original_revision": original["revision"], "start": 0, "end": .1, "channel": "left"}
    _, result = render(client, url, {"kind": "revision-comparison", "revision": revision["revision"], "comparison": parameters})
    tracks, evidence = read_triplet(client, result)
    assert 0.66 < evidence["common_gain"] < 0.67
    assert np.array_equal(tracks[0], -tracks[1])
    assert np.max(np.abs(tracks[2])) < PCM24_SCALE
