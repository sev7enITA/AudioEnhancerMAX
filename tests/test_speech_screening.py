"""Check the read-only research output and fail-closed model boundaries."""
from hashlib import sha256

import numpy as np
import soundfile as sf

from app.services import speech_screening as screening


def test_language_abstains_before_loading_model(tmp_path, monkeypatch):
    audio = tmp_path / "source.wav"
    sf.write(audio, np.ones(48_000 * 5) * 0.1, 48_000, subtype="PCM_24")
    def reject_model_access(*_):
        raise AssertionError("Model access")

    monkeypatch.setattr(screening, "_session", reject_model_access)
    report = screening.screen(audio, tmp_path / "model", "it")
    assert report["status"] == "abstain" and report["reason"] == "language-outside-pilot"
    assert report["source"]["sha256"] == sha256(audio.read_bytes()).hexdigest()
    assert report["windows"] == [] and report["screening_classification"] == "not-calibrated"


def test_research_window_records_logit_and_refuses_unverified_model(tmp_path, monkeypatch):
    audio = tmp_path / "received.wav"
    sf.write(audio, np.ones(48_000 * 9) * 0.1, 48_000, subtype="PCM_24")
    monkeypatch.setattr(screening, "_voice_regions", lambda _: (
        [{"start": 0, "end": 52_000}], {"name": "Controlled voice-activity fixture"},
    ))
    model = tmp_path / "detector.onnx"
    model.write_bytes(b"not the distributed artifact")
    rejected = screening.screen(audio, model, "en")
    assert rejected["status"] == "abstain" and rejected["reason"] == "pinned-model-unavailable"
    assert rejected["windows"][0]["reason"] == "pinned-model-unavailable"
    assert rejected["windows"][1]["reason"] == "insufficient-speech"

    class FakeSession:
        def run(self, names, feed):
            assert names == ["logits"] and feed["wav"].shape == (1, 64_600)
            return [np.array([[12.0, -4.25]])]

    monkeypatch.setattr(screening, "_session", lambda _: (FakeSession(), "controlled-fixture"))
    measured = screening.screen(audio, model, "en")
    assert measured["status"] == "observed"
    assert measured["screening_classification"] == "not-calibrated"
    assert measured["model"]["sha256"] == screening.MODEL_SHA256
    assert measured["windows"][0]["raw_bona_fide_logit"] == -4.25
    assert measured["windows"][1]["status"] == "abstain"
    assert measured["review_status"] == "pending-human-review"
    assert measured["source"]["sha256"] == sha256(audio.read_bytes()).hexdigest()
