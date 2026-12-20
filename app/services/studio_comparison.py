"""Frame-aligned listening artifacts and evidence for two saved Studio revisions."""
from contextlib import ExitStack, closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

import numpy as np
from pydantic import Field
import soundfile as sf

from app.release import APP_BUILD, APP_VERSION
from app.services import project_studio as studio, studio_file_identity
from app.services.artifact_store import atomic_json, sha256_file

MAX_PASSAGE_SECONDS = 60
PCM24_SCALE = 1 << 23
VARIANTS = ("original", "revision", "residual")
REVIEW_SCHEMA = "audioenhancermax.studio-listening-decision/v1"
Channel = Literal["stereo", "left", "right"]
CHANNELS = {"stereo": slice(None), "left": slice(0, 1), "right": slice(1, 2)}


class Comparison(studio.StudioModel):
    original_revision: int = Field(ge=1)
    start: studio.SECONDS
    end: studio.SECONDS
    channel: Channel = "stereo"


class ListeningDecision(studio.StudioModel):
    decision: Literal["revision-accepted", "needs-work", "inconclusive"]
    reviewer: str = Field(min_length=1, max_length=80)
    comparison_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def frame_window(original, revision, request: Comparison) -> tuple[int, int]:
    if original["id"] != revision["id"] or original["revision"] >= revision["revision"]:
        raise ValueError("Choose an original Studio revision earlier than the current revision.")
    first, last = (round(value * studio.RATE) for value in (request.start, request.end))
    if not 0 < last - first <= MAX_PASSAGE_SECONDS * studio.RATE:
        raise ValueError("Select an interval longer than zero and up to 60 seconds.")
    clips = [clip for project in (original, revision) for clip in project["clips"]]
    if not any(round(clip["start"] * studio.RATE) < last and round(studio.clip_end(clip) * studio.RATE) > first
               for clip in clips):
        raise ValueError("The selected interval does not overlap a clip in either revision.")
    return first, last


def passage_snapshot(project, first, last) -> dict:
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    active_tracks = {track["id"] for track in project["tracks"] if not track["muted"]}
    active_assets = {
        clip["asset_id"] for clip in project["clips"] if clip["track_id"] in active_tracks
        and round(clip["start"] * studio.RATE) < last and round(studio.clip_end(clip) * studio.RATE) > first
    }
    sources = {asset["id"]: {"original_sha256": asset["sha256"], "studio_pcm_sha256": asset.get("pcm_sha256")}
               for asset in project["assets"] if asset["id"] in active_assets}
    return {
        "revision": project["revision"],
        "document_sha256": sha256(studio_file_identity.canonical(document)).hexdigest(),
        "sources": sources,
    }


def _render_passage(project, window, channel, progress):
    first, last = window
    audio = np.empty((last - first, 2 if channel == "stereo" else 1), dtype=np.float32)
    offset = 0
    with closing(studio.mix_blocks(project, window=window, preserve_state=True)) as blocks:
        for mix, fraction in blocks:
            audio[offset:offset + len(mix)] = mix[:, CHANNELS[channel]]
            offset += len(mix)
            progress(fraction)
    if offset != len(audio) or not np.isfinite(audio).all():
        raise ValueError("The selected Studio passage could not be rendered as finite PCM.")
    return audio


def _verify_written(paths, frames, channels) -> int:
    maximum_error = 0
    with ExitStack() as stack:
        streams = [stack.enter_context(sf.SoundFile(path)) for path in paths]
        if any((len(stream), stream.samplerate, stream.channels, stream.subtype) !=
               (frames, studio.RATE, channels, "PCM_24") for stream in streams):
            raise OSError("A comparison output has an unexpected PCM format.")
        for start in range(0, frames, studio.BLOCK):
            count = min(studio.BLOCK, frames - start)
            original, revision, residual = (
                stream.read(count, dtype="int32", always_2d=True) >> 8 for stream in streams
            )
            maximum_error = max(maximum_error, int(np.max(np.abs(original - revision - residual))))
    if maximum_error:
        raise OSError("Comparison PCM failed the sample reconstruction check.")
    return maximum_error


def compare(original, revision, request: Comparison, output: Path, identity: str, progress,
            version: str, build: str) -> dict:
    window = frame_window(original, revision, request)
    original_audio = _render_passage(original, window, request.channel, lambda value: progress(value * 0.35))
    revision_audio = _render_passage(revision, window, request.channel, lambda value: progress(0.35 + value * 0.35))
    frames, channels = original_audio.shape
    # Keep one gain for all three variants. Two codes of margin absorb independent rounding.
    peaks = [
        max(float(np.max(np.abs(a))), float(np.max(np.abs(b))), float(np.max(np.abs(a - b))))
        for a, b in zip(np.array_split(original_audio, max(1, frames // studio.BLOCK)),
                        np.array_split(revision_audio, max(1, frames // studio.BLOCK)))
    ]
    peak = max(peaks)
    gain = min(1.0, (PCM24_SCALE - 3) / (PCM24_SCALE * peak)) if peak else 1.0
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".comparison-", dir=output) as temporary:
        stage = Path(temporary)
        files = [stage / f"{name}.wav" for name in VARIANTS]
        with ExitStack() as stack:
            writers = [stack.enter_context(sf.SoundFile(path, "w", studio.RATE, channels, "PCM_24", format="WAV"))
                       for path in files]
            for first in range(0, frames, studio.BLOCK):
                end = min(first + studio.BLOCK, frames)
                a, b = [np.rint(samples[first:end].astype(np.float64) * (gain * PCM24_SCALE)).astype(np.int32)
                        for samples in (original_audio, revision_audio)]
                for writer, samples in zip(writers, (a, b, a - b)):
                    writer.write(samples << 8)
                progress(0.7 + 0.2 * end / frames)
        maximum_error = _verify_written(files, frames, channels)
        data = {
            "schema": "audioenhancermax.studio-comparison/v1",
            "comparison_id": identity,
            "project_id": revision["id"],
            "created_at": studio.now(),
            "app": {"version": version, "build": build},
            "origin": "local-studio-mixer",
            "review_status": "unreviewed",
            "alignment": "same-project-timeline-frames",
            "subtraction": "original-minus-revision-pcm24",
            "first_frame": window[0],
            "end_frame_exclusive": window[1],
            "frames": frames,
            "sample_rate_hz": studio.RATE,
            "format": "WAV_PCM_24",
            "channel": request.channel,
            "channel_count": channels,
            "common_gain": gain,
            "reconstruction_max_lsb": maximum_error,
            "original": passage_snapshot(original, *window),
            "revision": passage_snapshot(revision, *window),
            "files": {name: {"path": path.name, "sha256": sha256_file(path), "bytes": path.stat().st_size}
                      for name, path in zip(VARIANTS, files)},
        }
        atomic_json(stage / "report.json", data)
        stage.rename(output / f"{identity}-comparison")
    return data


def listening_review(project_id: str, identity: str, result: dict, selection: ListeningDecision) -> dict:
    reviewer = selection.reviewer.strip()
    if not reviewer or not reviewer.isprintable():
        raise ValueError("Enter a reviewer name or identifier.")
    if selection.comparison_sha256 != result["report_sha256"]:
        raise studio.StaleStudioProject("Reload the original comparison evidence before recording a decision.")

    root = studio.project_path(project_id) / "output" / f"{identity}-comparison"
    report_file = root / "report.json"
    with report_file.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if sha256(raw).hexdigest() != result["report_sha256"]:
        raise studio.StaleStudioProject("The comparison report changed. Render it again before recording a decision.")
    report = json.loads(raw)
    for variant in VARIANTS:
        path = root / f"{variant}.wav"
        entry = report["files"][variant]
        if path.is_symlink() or path.stat().st_size != entry["bytes"] or sha256_file(path) != entry["sha256"]:
            raise studio.StaleStudioProject("A comparison WAV changed. Render it again before recording a decision.")

    destination = root / "listening-decision.json"
    if destination.exists():
        existing = json.loads(destination.read_text(encoding="utf-8"))
        claim = existing["claim"]
        studio_file_identity.verify(existing["signature"], [REVIEW_SCHEMA, claim])
        if (claim["comparison_sha256"], claim["reviewer"], claim["decision"]) == (
                selection.comparison_sha256, reviewer, selection.decision):
            return existing
        raise studio.StaleStudioProject("This comparison already has a signed decision. Render a new comparison to record another.")

    claim = {
        "project_id": project_id, "comparison_id": identity, "comparison_sha256": result["report_sha256"],
        "original_revision": report["original"]["revision"], "revision": report["revision"]["revision"],
        "original_document_sha256": report["original"]["document_sha256"],
        "revision_document_sha256": report["revision"]["document_sha256"],
        "first_frame": report["first_frame"], "end_frame_exclusive": report["end_frame_exclusive"],
        "sample_rate_hz": report["sample_rate_hz"], "channel": report["channel"],
        "audio_sha256": {name: report["files"][name]["sha256"] for name in VARIANTS},
        "reviewer": reviewer, "reviewer_identity": "self-declared",
        "decision": selection.decision, "decision_scope": "selected-listening-passage",
        "recorded_at": studio.now(), "clock": "local-system-clock",
        "app": {"version": APP_VERSION, "build": APP_BUILD},
    }
    key = studio_file_identity.signing_key(studio.studio_root() / "identity-signing")
    envelope = {"schema": REVIEW_SCHEMA, "claim": claim, "signature": studio_file_identity.sign(key, [REVIEW_SCHEMA, claim])}
    atomic_json(destination, envelope)
    return envelope
