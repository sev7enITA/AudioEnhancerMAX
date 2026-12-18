"""Generate and independently measure AudioSeal marks in a separate Studio WAV."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

from app.release import APP_BUILD, APP_VERSION
from app.services import audioseal_detector as detector, project_studio as studio, studio_credentials
from app.services.artifact_store import atomic_json, sha256_file

SCHEMA = "audioenhancermax.studio-audioseal/v1"
GENERATOR_NAME = "audioseal-generator.onnx"
GENERATOR_BYTES = 58_953_817
GENERATOR_SHA256 = "3b3211e0fb4cf513c9da0f4e45d523cf434426902ea9a78a16c68b33d224cf32"
MIN_FRAMES = studio.RATE
BLOCK_FRAMES = 8 * studio.RATE
MAX_FRAMES = 60 * studio.RATE
MAX_DELTA = 0.1
MIN_MARKED_FRACTION = 0.65
MIN_SIGNAL_INCREASE = 0.15
SIGNAL_THRESHOLD = 0.5
CONVERSION_RATIO = studio.RATE // detector.RATE


def _local_speech_windows(project: dict) -> tuple[list[tuple[int, int]], list[dict]]:
    clips, assets = studio_credentials.active_render_sources(project)
    sources = {
        asset["id"] for asset in assets
        if (asset.get("dialogue") or {}).get("take", {}).get("origin") == "local_render"
    }
    ranges = sorted((round(clip["start"] * studio.RATE), round(studio.clip_end(clip) * studio.RATE))
                    for clip in clips if clip["asset_id"] in sources)
    merged: list[tuple[int, int]] = []
    for first, last in ranges:
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    supported = [(first, last) for first, last in merged if last - first >= MIN_FRAMES]
    if not supported:
        raise ValueError("The WAV needs locally generated Studio dialogue lasting at least one second.")
    if sum(last - first for first, last in supported) > MAX_FRAMES:
        raise ValueError("This pilot marks up to 60 seconds of locally generated dialogue per delivery.")
    windows = []
    for first, last in supported:
        length = last - first
        chunks = (length + BLOCK_FRAMES - 1) // BLOCK_FRAMES
        windows.extend(
            (first + index * length // chunks, first + (index + 1) * length // chunks) for index in range(chunks)
        )
    skipped = [{"first_frame": first, "end_frame_exclusive": last, "reason": "shorter-than-one-second"}
               for first, last in merged if last - first < MIN_FRAMES]
    return windows, skipped


def _mono(audio):
    return resample_poly(audio.mean(axis=1), 1, CONVERSION_RATIO).astype(np.float32)


def _sessions():
    generator = detector.verified_model(GENERATOR_NAME, GENERATOR_BYTES, GENERATOR_SHA256)
    measurement = detector.verified_model()
    if generator is None or measurement is None:
        raise ValueError("Install the verified optional AudioSeal generator and detector in the local models folder.")
    try:
        return detector.onnx_session(generator), detector.onnx_session(measurement)
    except Exception as error:
        raise ValueError("The verified AudioSeal pair could not run locally.") from error


def _render_marked(audio, generator):
    mono = _mono(audio)
    padded = np.pad(mono, (0, -len(mono) % detector.HOP)).reshape(1, 1, -1)
    marked = generator.run(["watermarked"], {"audio": padded, "message": np.zeros((1, 16), dtype=np.int32)})[0]
    if marked.shape != padded.shape or not np.isfinite(marked).all():
        raise ValueError("AudioSeal returned invalid audio for one window.")
    delta = resample_poly((marked - padded)[0, 0, :len(mono)], CONVERSION_RATIO, 1)[:len(audio)]
    fade = min(round(studio.RATE * 0.01), len(delta) // 2)
    if fade:
        ramp = np.linspace(0, 1, fade, dtype=np.float32)
        delta[:fade] *= ramp
        delta[-fade:] *= ramp[::-1]
    result = audio + delta[:, None]
    if np.max(np.abs(delta)) > MAX_DELTA or np.max(np.abs(result)) >= 1:
        raise ValueError("The marked signal would exceed the pilot level or clip. Lower the render level and try again.")
    return result


def _copy_pcm(source, target, count):
    remaining = count
    while remaining:
        block = source.read(min(studio.BLOCK, remaining), dtype="int32")
        if not len(block):
            raise ValueError("The source WAV ended before its declared Studio timeline.")
        target.write(block)
        remaining -= len(block)


def _measure_window(session, source_audio, output_audio):
    baseline = detector.measure_frames(session, _mono(source_audio))
    marked = detector.measure_frames(session, _mono(output_audio))
    before = float(np.mean(baseline > SIGNAL_THRESHOLD))
    after = float(np.mean(marked > SIGNAL_THRESHOLD))
    difference = output_audio - source_audio
    if after < MIN_MARKED_FRACTION or after - before < MIN_SIGNAL_INCREASE:
        raise ValueError("The saved derivative did not improve the AudioSeal measure in every targeted window.")
    return {
        "input_fraction_above_signal_threshold": round(before, 5),
        "marked_fraction_above_signal_threshold": round(after, 5),
        "delta_rms": round(float(np.sqrt(np.mean(np.square(difference), dtype=np.float64))), 7),
    }


def _verify_and_measure(original, derivative, windows, session):
    checked = []
    with sf.SoundFile(original) as before, sf.SoundFile(derivative) as after:
        if (len(before), before.samplerate, before.channels, before.subtype) != (
            len(after), after.samplerate, after.channels, after.subtype,
        ):
            raise ValueError("The marked derivative changed the Studio WAV geometry.")
        cursor = 0
        for first, last in [*windows, (len(before), len(before))]:
            while cursor < first:
                count = min(studio.BLOCK, first - cursor)
                source = before.read(count, dtype="int32")
                result = after.read(count, dtype="int32")
                if len(source) != count or not np.array_equal(source, result):
                    raise ValueError("The derivative changed audio outside the selected speech windows.")
                cursor += count
            if last > first:
                length = last - first
                source = before.read(length, dtype="float32", always_2d=True)
                result = after.read(length, dtype="float32", always_2d=True)
                checked.append({"first_frame": first, "end_frame_exclusive": last,
                                **_measure_window(session, source, result)})
                cursor = last
    return checked


def mark(project: dict, parent_job: dict, root: Path, identity: str, progress) -> dict:
    windows, skipped = _local_speech_windows(project)
    parent = parent_job["id"]
    result = parent_job["result"]
    original = root / f"{parent}.wav"
    report = root / f"{parent}.json"
    if sha256_file(report) != result["report_sha256"]:
        raise ValueError("The processing report no longer matches the saved WAV render.")
    generator, measurement = _sessions()
    with TemporaryDirectory(prefix=".studio-audioseal-", dir=root) as temp:
        stage = Path(temp)
        snapshot, derivative = stage / "original.wav", stage / "marked.wav"
        studio_credentials.snapshot_render(original, snapshot, result["sha256"])
        try:
            with sf.SoundFile(snapshot) as source, sf.SoundFile(
                derivative, "w", studio.RATE, 2, format="WAV", subtype="PCM_24",
            ) as output:
                if ((source.samplerate, source.channels, source.subtype) != (studio.RATE, 2, "PCM_24")
                        or windows[-1][1] > len(source)):
                    raise ValueError("The WAV render does not match the saved speech geometry.")
                cursor = 0
                for index, (first, last) in enumerate(windows, 1):
                    _copy_pcm(source, output, first - cursor)
                    block = source.read(last - first, dtype="float32", always_2d=True)
                    output.write(_render_marked(block, generator))
                    cursor = last
                    progress(0.65 * index / len(windows))
                _copy_pcm(source, output, len(source) - cursor)
            checked = _verify_and_measure(snapshot, derivative, windows, measurement)
        except Exception as error:
            if isinstance(error, ValueError):
                raise
            raise ValueError("Studio could not produce and independently measure the marked WAV.") from error
        digest = sha256_file(derivative)
        atomic_json(stage / "report.json", {
            "schema": SCHEMA, "app_version": APP_VERSION, "app_build": APP_BUILD,
            "project_id": project["id"], "revision": project["revision"],
            "source_wav_sha256": result["sha256"], "processing_report_sha256": result["report_sha256"],
            "output_wav_sha256": digest, "sample_rate_hz": studio.RATE,
            "speech_basis": "locally-synthesized-studio-dialogue",
            "model_authority": "synath/audioseal-onnx", "model_license": "MIT",
            "model_revision": detector.MODEL_REVISION,
            "generator_sha256": GENERATOR_SHA256, "detector_sha256": detector.MODEL_SHA256,
            "marker_bits": 16, "marker_payload": "fixed-zero",
            "signal_threshold": SIGNAL_THRESHOLD, "min_marked_fraction": MIN_MARKED_FRACTION,
            "min_signal_increase": MIN_SIGNAL_INCREASE, "pcm_outside_windows": "bit-exact",
            "outputs_checked": checked, "unmarked_short_intervals": skipped,
            "human_review": "pending-human-review",
        })
        snapshot.unlink()
        stage.rename(root / f"{identity}-audioseal")
    return {"extension": "wav", "sha256": digest, "marked_window_count": len(checked)}
