"""Sound and signature gates for a Low Cut bounce receipt."""
import json

import numpy as np
import pytest
import soundfile as sf

from app.services import low_cut_bounce as bounce


def test_receipt_requires_a_matching_full_length_bounce(tmp_path, monkeypatch):
    monkeypatch.setattr(bounce, "DATA_DIR", tmp_path)
    monkeypatch.setattr(bounce, "_signed_bundle", lambda _: {"bundle_id": bounce.PLUGIN_ID})
    dry, wet = [tmp_path / name for name in ("dry.wav", "wet.wav")]
    samples = np.linspace(-.4, .4, 385, dtype=np.float32)
    sf.write(dry, samples, 48000, subtype="FLOAT")
    sf.write(wet, samples, 48000, subtype="FLOAT")
    result = bounce.sign_bounce(tmp_path / "test.vst3", dry, wet, 0, 0, "Test host")
    assert result["claim"]["measurement"]["samples_above_tolerance"] == 0
    assert result["claim"]["audio"]["frames"] == len(samples)
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(result))
    signer = result["signature"]["fingerprint"]
    assert bounce.verify_bounce(receipt, dry, wet, signer) == {
        "signature": "valid", "signer_sha256": signer, "files": {"input": "matches", "bounce": "matches"},
        "key_trust": "expected-key-matched",
    }
    sf.write(wet, -samples, 48000, subtype="FLOAT")
    assert bounce.verify_bounce(receipt, dry, wet, "0" * 64)["files"]["bounce"] == "mismatch"
    with pytest.raises(ValueError, match="within tolerance"):
        bounce.sign_bounce(tmp_path / "test.vst3", dry, wet, 0, 0, "Test host")
    sf.write(wet, samples[:-1], 48000, subtype="FLOAT")
    with pytest.raises(ValueError, match="same sample rate and frames"):
        bounce.sign_bounce(tmp_path / "test.vst3", dry, wet, 0, 0, "Test host")
    receipt.write_text(receipt.read_text().replace('"schema": ', '"schema": "ambiguous", "schema": ', 1))
    with pytest.raises(ValueError, match="ambiguous"):
        bounce.verify_bounce(receipt, dry, wet, None)
