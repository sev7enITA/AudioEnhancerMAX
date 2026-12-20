"""Protect frame accuracy, metering and saved-revision bindings in Studio Analysis."""

from contextlib import closing
from hashlib import sha256
from io import BytesIO

from fastapi.testclient import TestClient
import numpy as np
import pytest
import soundfile as sf

from app.main import app
from app.services import project_studio as studio, studio_file_identity


def make_studio(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18859))
    project = local.post("/api/studio/projects", json={"name": "Selection fixture"}).json()
    url = f"/api/studio/projects/{project['id']}"
    times = np.arange(studio.RATE * 2) / studio.RATE
    tone = 0.6 * np.sin(2 * np.pi * 1000 * times)
    source = BytesIO()
    sf.write(source, np.column_stack((tone, tone)), studio.RATE, format="WAV", subtype="PCM_24")
    uploaded = local.post(f"{url}/assets", files={"file": ("Fixture tone.wav", source.getvalue(), "audio/wav")})
    assert uploaded.status_code == 200, uploaded.text
    return local, url, project, uploaded.json()


def test_selection_measures_pre_export_stereo_clipping_and_preserves_history(tmp_path, monkeypatch):
    local, url, project, asset = make_studio(tmp_path, monkeypatch)
    first, second = project["tracks"][0], {"id": "second", "name": "Second"}
    clips = [
        {"id": key, "track_id": track["id"], "asset_id": asset["id"], "start": start, "out_point": 1.5}
        for key, track, start in [("a", first, 0), ("b", second, 0.5)]
    ]
    doc = {"name": project["name"], "tracks": [first, second], "clips": clips,
           "markers": [{"time": 62.5, "label": "Tail marker"}]}
    saved = local.put(url, json={"revision": 1, "label": "Added fixture tone", "document": doc})
    assert saved.status_code == 200, saved.text
    before = local.get(url).json()

    def measure(start, end, revision=2, **request):
        return local.post(
            f"{url}/selection-measurements",
            json={"revision": revision, "start_seconds": start, "end_seconds": end}, **request,
        )

    response = measure(0.5, 1.5)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store", response.text
    evidence = response.json()
    assert evidence["project_id"] == project["id"] and evidence["revision"] == before["revision"] == 2
    assert evidence["interval"] == {"start_frame": 24000, "end_frame": 72000, "sample_rate_hz": 48000,
                                    "end_exclusive": True}
    metrics = evidence["measurements"]
    assert evidence["loudness_status"] == "measured"
    assert metrics["integrated_loudness_lufs"] == pytest.approx(1.58, abs=0.06)
    assert metrics["estimated_true_peak_dbtp"] == pytest.approx(1.58, abs=0.06)
    assert metrics["clipped_sample_count"] == 36000
    assert evidence["sources"] == [{"asset_id": asset["id"], "original_sha256": asset["sha256"],
                                    "studio_pcm_sha256": asset["pcm_sha256"]}]
    document = {key: before[key] for key in studio.StudioDocument.model_fields}
    assert evidence["revision_document_sha256"] == sha256(studio_file_identity.canonical(document)).hexdigest()
    assert "Fixture tone.wav" not in response.text

    short = measure(0.125, 0.225).json()
    assert short["loudness_status"] == "too-short" and short["measurements"]["integrated_loudness_lufs"] is None
    assert short["measurements"]["estimated_true_peak_dbtp"] < 0
    quiet = measure(2, 3).json()
    assert quiet["loudness_status"] == "below-gate" and quiet["measurements"]["estimated_true_peak_dbtp"] is None
    assert quiet["measurements"]["clipped_sample_count"] == 0 and quiet["sources"] == []

    assert measure(0, 60.0001).status_code == 422
    assert measure(2, 2).status_code == 422
    assert measure(62, 63).status_code == 422
    assert measure(0.5, 1.5, revision=1).status_code == 409
    assert measure(0.5, 1.5, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert local.get(url).json() == before

    _, pcm = studio.media_paths(project["id"], asset)
    pcm.unlink()
    assert measure(0.5, 1.5).status_code == 404
    assert measure(2, 3).status_code == 200


def test_selection_effect_state_matches_the_same_frames_in_the_full_mix(tmp_path, monkeypatch):
    local, url, project, asset = make_studio(tmp_path, monkeypatch)
    track = project["tracks"][0]
    doc = {"name": project["name"], "tracks": [track], "clips": [
        {"id": "echo", "track_id": track["id"], "asset_id": asset["id"], "start": 0.125, "out_point": 1.6,
         "echo": 65, "ratio": 4, "clarity": 35, "fade_in": 0.15},
    ]}
    response = local.put(url, json={"revision": 1, "label": "Added effects", "document": doc})
    assert response.status_code == 200, response.text
    before = local.get(url).json()
    reply = local.post(f"{url}/selection-measurements",
                       json={"revision": 2, "start_seconds": 0.5834, "end_seconds": 1.3753})
    assert reply.status_code == 200, reply.text
    report = reply.json()
    with closing(studio.mix_blocks(before)) as mix:
        rendered = np.concatenate([block for block, _ in mix])
    interval = report["interval"]
    selected = rendered[interval["start_frame"]:interval["end_frame"]].astype("<f4", copy=False)
    assert report["mix_pcm_sha256"] == sha256(selected).hexdigest()
    assert local.get(url).json() == before
