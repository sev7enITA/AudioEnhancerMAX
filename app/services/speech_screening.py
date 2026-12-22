"""Opt-in research speech score using one verified offline ONNX model."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from functools import partial
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import stat

import av
import numpy as np
from scipy.signal import resample_poly

from app.release import APP_BUILD, APP_VERSION
from app.services.media_verification import PREVIEW_SECONDS, SAMPLE_RATE, matches_media_format, sample_audio_prefix

VERSION = "0.1.0"
SCHEMA = "audioenhancermax.speech-screening-research/v1"
MODEL_REPOSITORY = "SpeechAntiSpoofingBenchmarks/Nes2Net"
MODEL_REVISION = "8a5808563fc53dd3f762083fb1cef28115fed939"
MODEL_SHA256 = "3a01b306b760d950d52f2af54ceab40346ea06fe5ed9eaefa997071cfcaae41b"
MODEL_BYTES = 1_264_877_684
MODEL_RATE = 16_000
MODEL_WINDOW = 64_600
MINIMUM_VOICED = 24_000
AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".m4a"}
LOCAL_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _fingerprint(stream):
    digest = hashlib.sha256()
    for chunk in iter(partial(stream.read, 1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _state(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _audio_snapshot(path, language):
    suffix = path.suffix.lower()
    with os.fdopen(os.open(path, LOCAL_FLAGS), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0:
            raise OSError("Choose a nonempty regular file.")
        digest = _fingerprint(stream)
        stream.seek(0)
        metadata = {}
        waveform = np.empty(0, dtype=np.float32)
        reason = "language-outside-pilot" if language != "en" else None
        if reason is None:
            try:
                if suffix not in AUDIO_EXTENSIONS or not matches_media_format(stream, suffix):
                    raise ValueError("File format is outside the pilot.")
                waveform, metadata = sample_audio_prefix(stream, suffix)
                if metadata.get("status") or not np.isfinite(waveform).all():
                    reason = "audio-unavailable"
            except (av.FFmpegError, OSError, ValueError, OverflowError):
                reason = "audio-unavailable"
        if (_state(before) != _state(os.fstat(stream.fileno()))
                or _state(before) != _state(path.stat(follow_symlinks=False))):
            raise OSError("The input changed during inspection.")
    return waveform, {"sha256": digest, "size_bytes": before.st_size, **metadata}, reason


def _voice_regions(mono):
    from faster_whisper.utils import get_assets_path
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    assets = Path(get_assets_path())
    files = ("silero_encoder_v5.onnx", "silero_decoder_v5.onnx")
    digests = {name: hashlib.sha256((assets / name).read_bytes()).hexdigest() for name in files}
    regions = get_speech_timestamps(
        mono, vad_options=VadOptions(min_speech_duration_ms=250, speech_pad_ms=0),
    )
    return regions, {"name": "Silero VAD v5", "faster_whisper_version": version("faster-whisper"), "sha256": digests}


def _windows(mono, regions):
    result = []
    for first in range(0, len(mono) - MODEL_WINDOW + 1, MODEL_WINDOW):
        end = first + MODEL_WINDOW
        voiced = sum(max(0, min(end, item["end"]) - max(first, item["start"])) for item in regions)
        result.append({
            "start_seconds": round(first / MODEL_RATE, 5), "end_seconds": round(end / MODEL_RATE, 5),
            "voiced_seconds": round(voiced / MODEL_RATE, 5),
            **({"status": "eligible"} if voiced >= MINIMUM_VOICED else {
                "status": "abstain", "reason": "insufficient-speech",
            }),
        })
    return result


def _verified_model(path):
    with os.fdopen(os.open(path, LOCAL_FLAGS), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != MODEL_BYTES:
            raise ValueError("Unexpected ONNX length.")
        data = stream.read(MODEL_BYTES + 1)
    if len(data) != MODEL_BYTES or hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("Unverified ONNX bytes.")
    return data


def _session(path):
    import onnxruntime as ort

    checked_model = _verified_model(path)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(checked_model, sess_options=options, providers=["CPUExecutionProvider"])
    if ([item.name for item in session.get_inputs()], [item.name for item in session.get_outputs()]) != (["wav"], ["logits"]):
        raise ValueError("Unexpected ONNX model interface.")
    return session, ort.__version__


def screen(path: Path, model: Path | None, language: str) -> dict:
    waveform, source, reason = _audio_snapshot(path, language)
    return screen_samples(waveform, source, model, language, reason=reason)


def screen_samples(waveform, source, model, language, *, reason=None, session_factory=None):
    """Screen a bounded mono PCM snapshot with a caller-provided source reference."""
    if language != "en":
        reason = "language-outside-pilot"
    waveform = waveform[:PREVIEW_SECONDS * SAMPLE_RATE]
    report = {
        "schema": SCHEMA, "cli_version": VERSION, "app_version": APP_VERSION, "app_build": APP_BUILD,
        "analyzed_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": source, "declared_language": language, "status": "abstain", "windows": [],
        "window_seconds": MODEL_WINDOW / MODEL_RATE, "max_prefix_seconds": PREVIEW_SECONDS,
        "minimum_measured_speech_seconds": MINIMUM_VOICED / MODEL_RATE,
        "screening_classification": "not-calibrated",
        "review_status": "pending-human-review",
    }
    if reason:
        return dict(report, reason=reason)
    if len(waveform) < MODEL_WINDOW * SAMPLE_RATE // MODEL_RATE:
        return dict(report, reason="insufficient-audio-length")
    mono = resample_poly(waveform, 1, SAMPLE_RATE // MODEL_RATE).astype(np.float32)
    try:
        regions, vad = _voice_regions(mono)
    except (OSError, ImportError, ValueError, RuntimeError):
        return dict(report, reason="local-voice-activity-measurement-unavailable")
    windows = _windows(mono, regions)
    report.update(windows=windows, voiced_activity=vad)
    eligible = [(index * MODEL_WINDOW, window) for index, window in enumerate(windows)
                if window["status"] == "eligible"]
    if not eligible:
        return dict(report, reason="insufficient-speech")
    failure = None
    if model is None:
        failure = "model-not-selected"
    else:
        try:
            session, runtime = (session_factory or _session)(model)
        except Exception:
            failure = "pinned-model-unavailable"
    if failure:
        for _, window in eligible:
            window.update(status="abstain", reason=failure)
        return dict(report, reason=failure)
    scores = []
    try:
        for offset, _ in eligible:
            logits = session.run(["logits"], {"wav": mono[offset:offset + MODEL_WINDOW].reshape(1, -1)})[0]
            if logits.shape != (1, 2) or not np.isfinite(logits).all():
                raise ValueError("The verified model returned an invalid score.")
            scores.append(round(float(logits[0, 1]), 6))
    except Exception:
        for _, window in eligible:
            window.update(status="abstain", reason="inference-failed")
        return dict(report, reason="inference-failed")
    for (_, window), score in zip(eligible, scores):
        window.update(status="observed", raw_bona_fide_logit=score)
    return dict(report, status="observed", model={
        "repository": MODEL_REPOSITORY, "revision": MODEL_REVISION, "license": "MIT",
        "sha256": MODEL_SHA256, "runtime": f"ONNX Runtime {runtime}", "provider": "CPUExecutionProvider",
    })


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"AudioEnhancerMAX speech screening research {VERSION}")
    parser.add_argument("audio", type=Path)
    parser.add_argument("--language", required=True, choices=["en", "it", "other"])
    parser.add_argument("--model", type=Path, help="Local verified Nes2Net ONNX")
    args = parser.parse_args(argv)
    try:
        report = screen(args.audio, args.model, args.language)
    except (OSError, ValueError):
        parser.exit(1, "Use a stable local audio file and the verified optional model.\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
