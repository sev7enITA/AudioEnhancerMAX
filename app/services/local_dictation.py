"""Private push-to-talk recordings and resumable offline transcription."""

import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

import av
import numpy as np

from app.config import DATA_DIR
from app.services.artifact_store import atomic_json, sha256_file
from app.services.transcription import transcribe_solo_audio

ROOT = DATA_DIR / "dictation"
MAX_BYTES = 16 * 1024**2
RATE = 16_000
MAX_SECONDS = 60


def _paths(identity: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"[a-f0-9]{32}", identity):
        raise ValueError("Invalid dictation recording.")
    return ROOT / f"{identity}.media", ROOT / f"{identity}.json"


def stage(source) -> dict:
    ROOT.mkdir(parents=True, mode=0o700, exist_ok=True)
    identity = uuid4().hex
    recording, evidence = _paths(identity)
    with NamedTemporaryFile(prefix=".dictation-", dir=ROOT, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            data = source.read(MAX_BYTES + 1)
            if not data or len(data) > MAX_BYTES:
                raise ValueError("Keep each dictation under 60 seconds and 16 MB.")
            handle.write(data)
            handle.flush()
            temporary.replace(recording)
        finally:
            temporary.unlink(missing_ok=True)
    row = {"id": identity, "status": "recorded", "recording_sha256": sha256_file(recording)}
    atomic_json(evidence, row)
    return row


def _decode(source: Path) -> np.ndarray:
    buffers = []
    samples = 0
    try:
        with av.open(str(source), mode="r") as capture:
            if not capture.streams.audio:
                raise ValueError("The dictation recording contains no audio stream.")
            converter = av.AudioResampler(format="fltp", layout="mono", rate=RATE)
            for frame in capture.decode(capture.streams.audio[0]):
                for chunk in converter.resample(frame):
                    samples += chunk.samples
                    if samples > (MAX_SECONDS + 1) * RATE:
                        raise ValueError("Keep each dictation under 60 seconds.")
                    buffers.append(chunk.to_ndarray().reshape(-1))
            buffers.extend(chunk.to_ndarray().reshape(-1) for chunk in converter.resample(None))
    except av.error.FFmpegError as error:
        raise ValueError("The dictation recording could not be decoded.") from error
    if samples < RATE // 5:
        raise ValueError("Hold to dictate at least one complete word.")
    return np.concatenate(buffers)


def transcribe(identity: str) -> dict:
    recording, evidence = _paths(identity)
    row = json.loads(evidence.read_bytes())
    if row["recording_sha256"] != sha256_file(recording):
        raise ValueError("The saved dictation recording changed.")
    if row["status"] == "complete":
        return row
    audio = _decode(recording)
    try:
        result = transcribe_solo_audio(audio, None)
    except (OSError, RuntimeError) as error:
        raise ValueError("Local Whisper is unavailable. The recording is saved and can be retried.") from error
    text = " ".join(segment["text"].strip() for segment in result["segments"])
    completed = {**row, "status": "complete", "text": text, "language": result["language"], "model": result["model"]}
    atomic_json(evidence, completed)
    return completed


def recent() -> list[dict]:
    paths = sorted(ROOT.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    return [json.loads(path.read_bytes()) for path in paths[:20]]
