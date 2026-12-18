"""Check Studio comparison outcomes through the same-origin API."""
from io import BytesIO

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.services import project_studio as studio


def audio(seed):
    rng = np.random.default_rng(seed)
    time = np.arange(studio.RATE // 4) / studio.RATE
    chunks = []
    for frequency in rng.choice(np.geomspace(140, 3200, 40), 32, replace=False):
        section = np.sin(2 * np.pi * frequency * time) + 0.3 * np.sin(4 * np.pi * frequency * time)
        chunks.append(section * np.hanning(len(time)) * 0.15)
    return np.concatenate(chunks)


def binary(samples, fmt):
    buffer = BytesIO()
    sf.write(buffer, samples, studio.RATE, format=fmt, subtype="PCM_24")
    return buffer.getvalue()


def test_source_similarity_separates_byte_identity_and_acoustic_candidates(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18859))
    project = local.post("/api/studio/projects", json={"name": "Private Studio evidence"}).json()
    url = f"/api/studio/projects/{project['id']}"

    def stage(name, samples, fmt="WAV"):
        response = local.post(f"{url}/assets", files={"file": (f"{name}.{fmt.lower()}", binary(samples, fmt))})
        assert response.status_code == 200, response.text
        return response.json()

    signal = audio(71)
    reference = stage("private_reference", signal)
    derivative = stage("private_derivative", np.pad(signal * 0.4, (19_200, 0)), "FLAC")
    unrelated = stage("unrelated", audio(71_000))
    quiet = stage("silence", np.zeros_like(signal))

    def compare(other):
        return local.post(url + "/source-similarity", json={"revision": 1, "reference_id": reference["id"],
                                                           "candidate_id": other["id"]})

    response = compare(derivative)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    report = response.json()
    assert report["result"] == "candidate" and report["review_status"] == "pending-human-review"
    assert report["file_identity"] == "different-sha256"
    assert report["reference"]["original_sha256"] == reference["sha256"]
    assert report["candidate"]["prepared_pcm_sha256"] == derivative["pcm_sha256"]
    assert abs(report["alignment"]["candidate_offset_seconds"] - 0.4) <= 0.02
    assert "private_reference" not in response.text and "private_derivative" not in response.text
    assert compare(unrelated).json()["result"] == "below-threshold"
    abstained = compare(quiet).json()
    assert abstained["result"] == "abstain" and abstained["alignment"] is None
    assert abstained["candidate"]["reason"] == "insufficient-audible-frames"
    assert compare(reference).status_code == 422
    assert local.post(url + "/source-similarity", json={"revision": 1, "reference_id": reference["id"],
                      "candidate_id": quiet["id"]}, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert local.get(url).json()["revision"] == 1
