"""Check the optional mains observation from original bytes through the local verifier."""
from hashlib import sha256
from io import BytesIO

import numpy as np
import pytest
import soundfile as sf

from tests.test_media_verification import BINARY, CLIENT, ENDPOINT
from app.services import mains_frequency


def signal(nominal, seconds=17, noise=0.005):
    rate = 48_000
    frequency = nominal + 0.123
    time = np.arange(rate * seconds) / rate
    audio = 0.07 * np.sin(2 * np.pi * frequency * time) + 0.03 * np.sin(4 * np.pi * frequency * time)
    return audio + np.random.default_rng(16).normal(0, noise, len(time)), frequency


@pytest.mark.parametrize("nominal", [50, 60])
def test_local_mains_report_binds_observation_to_received_sha256(nominal):
    samples, frequency = signal(nominal)
    stream = BytesIO()
    sf.write(stream, samples, 48_000, format="WAV", subtype="PCM_24")
    wav = stream.getvalue()
    baseline = CLIENT.post(ENDPOINT, content=wav, headers=BINARY).json()
    assert "mains_frequency" not in baseline
    response = CLIENT.post(f"{ENDPOINT}&mains={nominal}", content=wav, headers=BINARY)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    report = response.json()
    assert report["asset"]["sha256"] == sha256(wav).hexdigest()
    result = report["mains_frequency"]
    assert result["reference_comparison"] == "not-performed" and result["review_status"] == "pending-human-review"
    assert result["status"] == "observed" and result["observed_windows"] == 3
    assert [window["start_seconds"] for window in result["windows"]] == [0, 4, 8]
    assert all(abs(window["frequency_hz"] - frequency) < 0.002 for window in result["windows"])


def test_trace_abstains_in_short_weak_offband_and_disagreeing_windows():
    rate = 48_000
    time = np.arange(rate * 8) / rate
    assert mains_frequency.measure(np.zeros(rate * 2), rate, 50)["status"] == "too-short"
    noise = np.random.default_rng(41).normal(0, 0.04, len(time))
    offband = 0.12 * np.sin(2 * np.pi * 51.05 * time)
    disagree = 0.07 * np.sin(2 * np.pi * 50.02 * time) + 0.03 * np.sin(2 * np.pi * 100.48 * time)
    for samples, reason in [(noise, "no-prominent-component"), (offband, "no-prominent-component"),
                            (disagree, "harmonics-disagree")]:
        result = mains_frequency.measure(samples, rate, 50)
        assert result["status"] == "abstain" and result["observed_windows"] == 0
        assert result["windows"] == [{"start_seconds": 0, "end_seconds": 8, "status": "abstain", "reason": reason}]
