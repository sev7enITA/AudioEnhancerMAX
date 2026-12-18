"""Measure narrow spectral components near a selected 50 or 60 Hz nominal."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import resample_poly

METHOD = "mono-hann-interpolated-harmonics-v1"
RATE = 400
WINDOW_SECONDS = 8
STEP_SECONDS = 4
HARMONICS = (1, 2)
SEARCH_HZ = 1.25
BAND_HZ = 0.45
MAX_DISAGREEMENT_HZ = 0.06
MIN_PROMINENCE_DB = 18


@dataclass(frozen=True)
class Peak:
    harmonic: int
    frequency: float
    prominence: float


def _peak(frequencies, density, nominal, harmonic) -> Peak | None:
    center = nominal * harmonic
    distance = np.abs(frequencies - center)
    indices = np.flatnonzero(distance <= SEARCH_HZ * harmonic)
    peak = int(indices[np.argmax(density[indices])])
    if not indices[0] < peak < indices[-1]:
        return None
    local_noise = density[(distance > 0.8 * harmonic) & (distance < 2 * harmonic)]
    prominence = 10 * np.log10(max(density[peak], 1e-30) / max(float(np.median(local_noise)), 1e-30))
    if prominence < MIN_PROMINENCE_DB or density[peak] < 1e-12:
        return None
    left, middle, right = np.log(np.maximum(density[peak - 1:peak + 2], 1e-30))
    curvature = left - 2 * middle + right
    correction = 0.5 * (left - right) / curvature if curvature < 0 else 0
    bin_spacing = frequencies[1] - frequencies[0]
    corrected = (frequencies[peak] + correction * bin_spacing) / harmonic
    if abs(corrected - nominal) > BAND_HZ:
        return None
    return Peak(harmonic, float(corrected), float(prominence))


def _window(segment, frequencies, taper, nfft, nominal, start):
    density = np.square(np.abs(np.fft.rfft((segment - segment.mean()) * taper, n=nfft))) / taper.sum() ** 2
    peaks = [peak for harmonic in HARMONICS if (peak := _peak(frequencies, density, nominal, harmonic))]
    window = {"start_seconds": start, "end_seconds": start + WINDOW_SECONDS}
    if not peaks:
        return {**window, "status": "abstain", "reason": "no-prominent-component"}
    if max(peak.frequency for peak in peaks) - min(peak.frequency for peak in peaks) > MAX_DISAGREEMENT_HZ:
        return {**window, "status": "abstain", "reason": "harmonics-disagree"}
    return {
        **window, "status": "observed",
        "frequency_hz": round(sum(peak.frequency for peak in peaks) / len(peaks), 5),
        "harmonics": [{"multiple": peak.harmonic, "prominence_db": round(peak.prominence, 2)} for peak in peaks],
    }


def measure(samples: np.ndarray, sample_rate: int, nominal: int) -> dict:
    report = {
        "method": METHOD, "scope": "first-audio-track-mono-prefix", "nominal_hz": nominal,
        "analyzed_seconds": round(len(samples) / sample_rate, 4),
        "analysis_sample_rate_hz": RATE, "window_seconds": WINDOW_SECONDS, "step_seconds": STEP_SECONDS,
        "band_tolerance_hz": BAND_HZ, "min_prominence_db": MIN_PROMINENCE_DB,
        "reference_comparison": "not-performed",
        "review_status": "pending-human-review",
    }
    if not np.isfinite(samples).all() or sample_rate % RATE != 0:
        return {**report, "status": "audio-unavailable", "windows": []}
    if len(samples) < sample_rate * WINDOW_SECONDS:
        return {**report, "status": "too-short", "windows": []}
    reduced = resample_poly(samples, 1, sample_rate // RATE)
    length = WINDOW_SECONDS * RATE
    nfft = 16 * length
    taper = np.hanning(length)
    frequencies = np.fft.rfftfreq(nfft, 1 / RATE)
    windows = [
        _window(reduced[start:start + length], frequencies, taper, nfft, nominal, start // RATE)
        for start in range(0, len(reduced) - length + 1, STEP_SECONDS * RATE)
    ]
    reviewed = sum(window["status"] == "observed" for window in windows)
    return {
        **report, "status": "observed" if reviewed else "abstain",
        "observed_windows": reviewed, "windows": windows,
    }
