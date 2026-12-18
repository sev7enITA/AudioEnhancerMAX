"""Check the Labs derivative through the saved Studio export path."""
from hashlib import sha256
from io import BytesIO

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from app.main import app
from app.services import dialogue, project_studio as studio, studio_audioseal
from tests.test_project_studio import source_bytes
from tests.test_studio_credentials import completed


def test_marked_delivery_changes_only_local_speech_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    monkeypatch.setattr(dialogue, "get_output_path",
                        lambda identity, suffix, ext=".wav": tmp_path / (identity + suffix + ext))

    def synthesize(_text, **_settings):
        phase = np.arange(2 * dialogue.RATE, dtype=np.float32) / dialogue.RATE
        return np.sin(2 * np.pi * 163 * phase) * 0.12, dialogue.RATE, {"engine": "test", "execution": "local-cpu"}

    class Generator:
        def run(self, names, feed):
            assert names == ["watermarked"] and feed["message"].shape == (1, 16)
            signal = feed["audio"]
            marker = (np.sin(np.arange(signal.shape[2]) / 14) * 0.003).astype(np.float32)
            return [signal + marker]

    class Detector:
        def __init__(self):
            self.calls = 0

        def run(self, names, feed):
            assert names == ["detection"]
            self.calls += 1
            base = float(self.calls % 2 == 0)
            return [np.broadcast_to([[[1-base], [base]]], (1, 2, feed["audio"].shape[2]))]

    monkeypatch.setattr(dialogue, "_synthesize_passage", synthesize)
    monkeypatch.setattr(studio_audioseal, "_sessions", lambda: (Generator(), Detector()))

    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18862))
    project = client.post("/api/studio/projects", json={"name":"Private audio delivery"}).json()
    root = f"/api/studio/projects/{project['id']}"
    turn = {"text": "Private script text.", "language": "en", "voice_id": "voice-en"}
    spoken = client.post("/api/tts/dialogue", json={"turns": [turn]})
    assert spoken.status_code == 200, spoken.text
    added = client.post(root+"/dialogue", json={"revision": 1, "render_id": spoken.json()["render_id"], "turns": [turn]})
    assert added.status_code == 200, added.text
    project = added.json()
    dry = client.post(root+"/assets", files={"file":("private-source.wav", source_bytes())}).json()
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"][0]["start"] = 0.2
    document["clips"].append({"id":"dry-after", "asset_id":dry["id"], "track_id":"track-1", "start":2.4, "out_point":1})
    confirmed = client.put(root,json={"revision":2,"document":document,"label":"Add dry reference"})
    assert confirmed.status_code == 200, confirmed.text
    revision = confirmed.json()["revision"]
    render = completed(client, root, {"revision":revision,"kind":"render","format":"wav"})
    payload = {"revision":revision,"kind":"audioseal-delivery","render_job_id":render["id"]}
    output = completed(client,root,payload)["result"]
    proof = client.get(output["report_url"]).json()
    assert proof["source_wav_sha256"] == render["result"]["sha256"]
    assert proof["processing_report_sha256"] == render["result"]["report_sha256"]
    assert proof["pcm_outside_windows"] == "bit-exact"
    assert proof["human_review"] == "pending-human-review"
    assert "Private script text" not in str(proof) and "private-source" not in str(proof)
    before_bytes = client.get(render["result"]["url"]).content
    after_bytes = client.get(output["url"]).content
    assert proof["output_wav_sha256"] == sha256(after_bytes).hexdigest() != sha256(before_bytes).hexdigest()
    before = sf.read(BytesIO(before_bytes), dtype="int32")[0]
    after = sf.read(BytesIO(after_bytes), dtype="int32")[0]
    window = proof["outputs_checked"][0]
    first, end = window["first_frame"], window["end_frame_exclusive"]
    saved_clip = confirmed.json()["clips"][0]
    assert first == 9600
    assert end == round(studio.clip_end(saved_clip) * studio.RATE)
    np.testing.assert_array_equal(before[:first],after[:first])
    np.testing.assert_array_equal(before[end:],after[end:])
    assert np.any(before[first:end] != after[first:end])
    assert client.get(root).json()["revision"] == revision

    (studio.project_path(project["id"])/"output"/f"{render['id']}.json").write_text("{}")
    blocked = completed(client,root,payload,"error")
    assert client.get(root+f"/jobs/{blocked['id']}/file").status_code == 404
