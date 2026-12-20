"""Measure the unquantized local Studio mix over a saved timeline interval."""

from contextlib import closing
from hashlib import sha256
from importlib.metadata import version
from os import getenv

import numpy as np
from scipy import __version__ as scipy_version
from pydantic import Field

from app.release import APP_BUILD, APP_VERSION
from app.services import project_studio as studio, studio_comparison
from app.services.delivery_compliance import measure_audio

MAX_SECONDS = 60
LOUDNESS_BLOCK_FRAMES = studio.RATE * 2 // 5


class SelectionMeasurements(studio.StudioModel):
    revision: int = Field(ge=1)
    start_seconds: studio.SECONDS
    end_seconds: studio.SECONDS


def measure(project: dict, selection: SelectionMeasurements) -> dict:
    first = round(selection.start_seconds * studio.RATE)
    last = round(selection.end_seconds * studio.RATE)
    frame_count = last - first
    if not 0 < frame_count <= MAX_SECONDS * studio.RATE:
        raise ValueError(f"Select an interval at least one sample long and up to {MAX_SECONDS} seconds.")

    timeline_end = max(
        (0, *(studio.clip_end(clip) for clip in project["clips"]),
         *(marker["time"] for marker in project["markers"]),
         *(cue["end"] for cue in project["caption_timeline"])),
    )
    if last > round(timeline_end * studio.RATE):
        raise ValueError("The selection ends beyond the saved Studio timeline.")

    snapshot = studio_comparison.passage_snapshot(project, first, last)
    # The receipt binds the float mix before any export quantization or limiter.
    samples = np.empty((frame_count, 2), dtype="<f4")
    offset = 0
    with closing(studio.mix_blocks(project, window=(first, last), preserve_state=True)) as blocks:
        for block, _ in blocks:
            next_offset = offset + len(block)
            samples[offset:next_offset] = block
            offset = next_offset
    if offset != frame_count:
        raise ValueError("Studio returned an incomplete audio interval.")

    measurements = measure_audio(samples, studio.RATE)
    loudness_status = "measured"
    if frame_count < LOUDNESS_BLOCK_FRAMES:
        loudness_status = "too-short"
    elif measurements["integrated_loudness_lufs"] is None:
        loudness_status = "below-gate"

    return {
        "schema": "audioenhancermax.studio-selection-measurements/v1",
        "project_id": project["id"],
        "revision": snapshot["revision"],
        "revision_document_sha256": snapshot["document_sha256"],
        "app_version": APP_VERSION,
        "app_build": getenv("AEMAX_BUILD_NUMBER", APP_BUILD),
        "interval": {"start_frame": first, "end_frame": last, "sample_rate_hz": studio.RATE, "end_exclusive": True},
        "measurements": measurements,
        "loudness_status": loudness_status,
        "methods": {
            "loudness": "pyloudnorm BS.1770 integrated, 400 ms gating blocks",
            "pyloudnorm_version": version("pyloudnorm"),
            "scipy_version": scipy_version,
            "clipping": "Individual channel samples at or beyond full scale before export",
            "mix_pcm_format": "interleaved stereo float32 little-endian",
        },
        "mix_pcm_sha256": sha256(samples).hexdigest(),
        "sources": [{"asset_id": asset_id, **digests} for asset_id, digests in sorted(snapshot["sources"].items())],
        "evidence_status": "unsigned-local-measurement",
    }
