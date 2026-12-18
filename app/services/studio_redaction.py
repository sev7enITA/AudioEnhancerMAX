"""Generate and validate media-only, range-silenced Studio derivatives."""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import struct
from tempfile import TemporaryDirectory

import numpy as np
from pydantic import Field, model_validator
import soundfile as sf

from app.services import project_studio as studio, studio_file_identity, studio_delivery_policy
from app.services.artifact_store import atomic_json

PUBLIC_SCHEMA = "audioenhancermax.studio-minimized-delivery/v1"
INTERNAL_SCHEMA = "audioenhancermax.studio-minimized-delivery-internal/v1"
WAV_HEADER = struct.Struct("<4sI4s4sIHHIIHH4sI")
BYTES_PER_FRAME = 6


class FrameRange(studio.StudioModel):
    first_frame: int = Field(ge=0, strict=True)
    end_frame_exclusive: int = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_frame_exclusive <= self.first_frame:
            raise ValueError("A silence interval must end after it starts.")
        return self


class Redaction(studio.StudioModel):
    ranges: list[FrameRange] = Field(min_length=1, max_length=16)


def checked_ranges(project: dict, request: Redaction) -> tuple[int, list[tuple[int, int]]]:
    audible = {track["id"] for track in project["tracks"] if not track["muted"]}
    ends = [studio.clip_end(clip) for clip in project["clips"] if clip["track_id"] in audible]
    frames = round(max(ends, default=0) * studio.RATE)
    ranges: list[tuple[int, int]] = []
    for first, last in sorted((item.first_frame, item.end_frame_exclusive) for item in request.ranges):
        if last > frames:
            raise ValueError("Keep silence intervals within the audible timeline.")
        if ranges and first <= ranges[-1][1]:
            ranges[-1] = ranges[-1][0], max(ranges[-1][1], last)
        else:
            ranges.append((first, last))
    return frames, ranges


def verify_wav(path: Path, frames: int, ranges: list[tuple[int, int]]) -> str:
    """Verify the exact header/extent and zero bytes in every selected PCM interval."""
    payload = frames * BYTES_PER_FRAME
    expected = WAV_HEADER.pack(b"RIFF", payload + 36, b"WAVE", b"fmt ", 16, 1, 2,
                               studio.RATE, studio.RATE * BYTES_PER_FRAME, BYTES_PER_FRAME, 24, b"data", payload)
    with path.open("rb") as stream:
        if stream.read(WAV_HEADER.size) != expected or path.stat().st_size != WAV_HEADER.size + payload:
            raise ValueError("Delivery contains an unexpected WAV structure or trailing data.")
        for first, last in ranges:
            stream.seek(WAV_HEADER.size + first * BYTES_PER_FRAME)
            remaining = (last - first) * BYTES_PER_FRAME
            while remaining:
                amount = min(remaining, 256 * 1024)
                block = stream.read(amount)
                if len(block) != amount or block != bytes(amount):
                    raise ValueError("Delivery contains nonzero audio in a selected silence interval.")
                remaining -= amount
    return studio.sha256_file(path)


def render(project, request, output: Path, identity: str, progress) -> dict:
    frames, ranges = checked_ranges(project, request)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".delivery-", dir=output) as temporary:
        stage = Path(temporary)
        media = stage / "delivery.wav"
        offset = 0
        with closing(studio.mix_blocks(project)) as blocks, sf.SoundFile(
            media, "w", studio.RATE, 2, "PCM_24", format="WAV",
        ) as writer:
            for mix, fraction in blocks:
                stop = offset + len(mix)
                for first, last in ranges:
                    if first < stop and offset < last:
                        mix[max(first, offset) - offset:min(last, stop) - offset] = 0
                if not np.isfinite(mix).all():
                    raise ValueError("Delivery could not be rendered as finite PCM.")
                writer.write(np.clip(mix, -1, 1))
                offset = stop
                progress(fraction * 0.8)
        if offset != frames:
            raise ValueError("Delivery length differs from the frozen timeline.")
        digest = verify_wav(media, frames, ranges)
        delivery = {
            "schema": PUBLIC_SCHEMA,
            "audio": {"sha256": digest, "format": "WAV_PCM_24", "sample_rate_hz": studio.RATE,
                      "channels": 2, "frames": frames},
            "checks": {
                "wav_chunks": ["fmt ", "data"], "selected_intervals": "verified-silent",
                "delivery_policy": studio_delivery_policy.evaluate(
                    studio_delivery_policy.MINIMIZED, "delivery", {"structure_checked":True,"silence_checked":True},
                ),
            },
            "review_status": "operator-content-review-pending",
        }
        active_tracks = {track["id"] for track in project["tracks"] if not track["muted"]}
        asset_ids = {clip["asset_id"] for clip in project["clips"] if clip["track_id"] in active_tracks}
        document = {key: project[key] for key in studio.StudioDocument.model_fields}
        internal = {
            "schema": INTERNAL_SCHEMA,
            "delivery": delivery,
            "project_id": project["id"],
            "revision": project["revision"],
            "document_sha256": sha256(studio_file_identity.canonical(document)).hexdigest(),
            "intervals": [{"first_frame": first, "end_frame_exclusive": last} for first, last in ranges],
            "sources": {asset["id"]: {"original_sha256": asset["sha256"],
                                      "studio_pcm_sha256": asset.get("pcm_sha256")}
                        for asset in project["assets"] if asset["id"] in asset_ids},
        }
        atomic_json(stage / "public.json", delivery)
        atomic_json(stage / "internal.json", internal)
        progress(0.95)
        stage.rename(output / f"{identity}-redaction")
    return {"extension": "wav", "sha256": digest, "frames": frames, "interval_count": len(ranges)}
