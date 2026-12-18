"""Bounded local audio comparison for candidate review."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import gcd
from typing import NamedTuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import resample_poly
import soundfile as sf

from app.release import APP_BUILD, APP_VERSION
from app.services import project_studio as studio

SCHEMA = "audioenhancermax.studio-acoustic-similarity/v1"
RATE = 16_000
RESAMPLE_GCD = gcd(RATE, studio.RATE)
WINDOW = 640
STEP = 320
BAND_EDGES = np.rint(np.geomspace(100, 6500, 25) / (RATE / WINDOW)).astype(int)
MIN_OVERLAP = 200
MIN_INFORMATIVE = 100
MAX_OFFSET = 75
MAX_SECONDS = 30
CANDIDATE_THRESHOLD = 0.90
HOP_SECONDS = STEP / RATE


class Score(NamedTuple):
    similarity: float
    offset: int
    overlap: int
    informative: int


@dataclass(frozen=True)
class Profile:
    features: np.ndarray | None
    informative: np.ndarray | None
    analyzed_samples: int
    reason: str | None = None


def _profile(samples: np.ndarray) -> Profile:
    if not len(samples) or not np.isfinite(samples).all():
        return Profile(None, None, 0, "unreadable-samples")
    samples = resample_poly(samples, RATE // RESAMPLE_GCD, studio.RATE // RESAMPLE_GCD)
    if len(samples) < (MIN_OVERLAP - 1) * STEP + WINDOW:
        return Profile(None, None, len(samples), "too-short")
    windows = sliding_window_view(samples, WINDOW)[::STEP]
    active = np.mean(np.square(windows, dtype=np.float64), axis=1) > 1e-5
    if np.count_nonzero(active) < MIN_INFORMATIVE:
        return Profile(None, None, len(samples), "insufficient-audible-frames")
    power = np.square(np.abs(np.fft.rfft(windows * np.hanning(WINDOW), axis=1)))
    cumulative = np.cumsum(power, axis=1)
    bands = cumulative[:, BAND_EDGES[1:] - 1] - cumulative[:, BAND_EDGES[:-1] - 1]
    total = np.maximum(bands.sum(axis=1, keepdims=True), 1e-14)
    spectrum = 10 * np.log10(np.clip(bands / total, 1e-4, 1))
    features = spectrum - np.median(spectrum[active], axis=0)
    informative = active & (np.mean(np.square(features), axis=1) >= 4)
    if np.count_nonzero(informative) < MIN_INFORMATIVE:
        return Profile(None, None, len(samples), "insufficient-spectral-variation")
    return Profile(features, informative, len(samples))


def _read_profile(project_id: str, asset: dict) -> Profile:
    if not asset.get("pcm_sha256"):
        raise ValueError("Prepare both sources with this version of Studio before comparing them.")
    path = studio.checked_pcm(project_id, asset)
    try:
        with sf.SoundFile(path) as file:
            if file.samplerate != studio.RATE or file.channels != 2 or file.subtype != "PCM_24":
                raise ValueError("Studio could not read the recorded analysis format.")
            samples = file.read(studio.RATE * MAX_SECONDS, dtype="float32", always_2d=True)
    except sf.LibsndfileError as error:
        raise ValueError("Studio could not read one of the prepared WAV sources.") from error
    if studio.sha256_file(path) != asset["pcm_sha256"]:
        raise studio.MissingStudioMedia("A prepared source changed during comparison.")
    return _profile(samples.mean(axis=1))


def _best(reference: Profile, candidate: Profile) -> Score | None:
    if reference.features is None or candidate.features is None:
        return None
    assert reference.informative is not None and candidate.informative is not None
    best = None
    for offset in range(-MAX_OFFSET, MAX_OFFSET + 1):
        first, second = max(0, -offset), max(0, offset)
        overlap = min(len(reference.features) - first, len(candidate.features) - second)
        if overlap < MIN_OVERLAP:
            continue
        reference_slice, candidate_slice = slice(first, first + overlap), slice(second, second + overlap)
        lhs_active = reference.informative[reference_slice]
        rhs_active = candidate.informative[candidate_slice]
        active = lhs_active & rhs_active
        shared = int(np.count_nonzero(active))
        if shared < MIN_INFORMATIVE or shared < 0.6 * np.count_nonzero(lhs_active | rhs_active):
            continue
        lhs = reference.features[reference_slice][active]
        rhs = candidate.features[candidate_slice][active]
        similarity = np.einsum("ij,ij->i", lhs, rhs) / (np.linalg.norm(lhs, axis=1) * np.linalg.norm(rhs, axis=1))
        score = Score(float(np.mean(similarity)), offset, overlap, shared)
        if best is None or (score.similarity, -abs(offset)) > (best.similarity, -abs(best.offset)):
            best = score
    return best


def _source_record(asset: dict, profile: Profile) -> dict:
    return {"asset_id": asset["id"], "original_sha256": asset["sha256"],
            "prepared_pcm_sha256": asset["pcm_sha256"], "sampled_seconds": profile.analyzed_samples / RATE,
            "reason": profile.reason}


def compare(project: dict, reference_id: str, candidate_id: str) -> dict:
    if reference_id == candidate_id:
        raise ValueError("Select two different Studio assets.")
    assets = {asset["id"]: asset for asset in project["assets"]}
    if reference_id not in assets or candidate_id not in assets:
        raise ValueError("Choose two media sources from this project.")
    reference, candidate = assets[reference_id], assets[candidate_id]
    first = _read_profile(project["id"], reference)
    second = _read_profile(project["id"], candidate)
    best = _best(first, second)
    alignment = None
    if best is not None:
        start_reference, start_candidate = max(0, -best.offset), max(0, best.offset)
        overlap_seconds = (best.overlap - 1) * HOP_SECONDS + WINDOW / RATE
        alignment = {
            "score": round(float(np.clip(best.similarity, -1, 1)), 4),
            "candidate_offset_seconds": round(best.offset * HOP_SECONDS, 3),
            "reference_start_seconds": round(start_reference * HOP_SECONDS, 3),
            "candidate_start_seconds": round(start_candidate * HOP_SECONDS, 3),
            "overlap_seconds": round(overlap_seconds, 3),
            "shared_informative_frames": best.informative,
        }
    return {
        "schema": SCHEMA, "app_version": APP_VERSION, "app_build": APP_BUILD,
        "analyzed_at_utc": datetime.now(timezone.utc).isoformat(),
        "project_id": project["id"], "revision": project["revision"],
        "reference": _source_record(reference, first), "candidate": _source_record(candidate, second),
        "file_identity": "same-sha256" if reference["sha256"] == candidate["sha256"] else "different-sha256",
        "method": {
            "id": "log-band-aligned-mono-v1", "sample_rate_hz": RATE, "max_prefix_seconds": MAX_SECONDS,
            "frame_window_seconds": WINDOW / RATE, "frame_hop_seconds": HOP_SECONDS,
            "max_alignment_offset_seconds": MAX_OFFSET * HOP_SECONDS,
            "minimum_overlap_frames": MIN_OVERLAP, "minimum_informative_frames": MIN_INFORMATIVE,
            "candidate_threshold": CANDIDATE_THRESHOLD,
        },
        "result": "abstain" if best is None else (
            "candidate" if best.similarity >= CANDIDATE_THRESHOLD else "below-threshold"
        ),
        "alignment": alignment,
        "review_status": "pending-human-review",
    }
