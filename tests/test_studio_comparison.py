from hashlib import sha256
from io import BytesIO
import time

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.services import project_studio as studio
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
    assert client.get(url).json() == revision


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
