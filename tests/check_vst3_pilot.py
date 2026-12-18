"""Reproduce the Low Cut VST3 reference comparison through the Pedalboard host."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np
from pedalboard import load_plugin
from scipy.signal import lfilter


def fixture(sample_rate: int, channels: int, frames: int) -> np.ndarray:
    t = np.arange(frames, dtype=np.float64) / sample_rate
    return np.asarray(
        [0.2 * np.sin(2 * np.pi * 23 * t + channel)
         + 0.3 * np.sin(2 * np.pi * 801 * t + .5 * channel)
         for channel in range(channels)],
        dtype=np.float32,
    )


def compare(module: Path) -> dict:
    effect = load_plugin(str(module))
    checks = []
    for sample_rate in (44_100, 48_000, 96_000):
        for channels in (1, 2):
            audio = fixture(sample_rate, channels, sample_rate // 3)
            effect.low_cut = "Off"
            effect.output_trim_db = 0.0
            assert np.array_equal(audio, effect.process(audio, sample_rate, buffer_size=257))
            effect.low_cut = "70 Hz"
            weight = -np.expm1(-2 * np.pi * 70 / sample_rate)
            reference = audio - lfilter([weight], [1, weight - 1], audio)
            first = effect.process(audio, sample_rate, buffer_size=64)
            second = effect.process(audio, sample_rate, buffer_size=1024)
            assert np.array_equal(first, second)
            error = float(np.max(np.abs(first - reference)))
            assert error < 1e-7
            effect.bypass = True
            assert np.array_equal(audio, effect.process(audio, sample_rate, buffer_size=257))
            effect.bypass = False
            checks.append({"sample_rate_hz": sample_rate, "channels": channels,
                           "reference_max_abs_error": error, "block_sizes": [64, 257, 1024],
                           "identity_off": True, "bypass_bit_exact": True})
    return {"host": "Spotify Pedalboard", "audio_mode": "offline-render", "cases": checks}


def timed_host_pilot(module: Path, sample_rate: int, block: int, seconds: int) -> dict:
    effect = load_plugin(str(module))
    effect.low_cut = "70 Hz"
    audio = fixture(sample_rate, 2, block)
    effect.process(audio, sample_rate, buffer_size=block)
    stride_ns = round(1_000_000_000 * block / sample_rate)
    periods = seconds * sample_rate // block
    start = time.monotonic_ns()
    durations = np.empty(periods, dtype=np.float64)
    missed = 0
    for index in range(periods):
        ready_at = start + stride_ns * index
        waiting = ready_at - time.monotonic_ns()
        if waiting > 0:
            time.sleep(waiting / 1_000_000_000)
        began = time.monotonic_ns()
        output = effect.process(audio, sample_rate, buffer_size=block, reset=False)
        finished = time.monotonic_ns()
        assert output.shape == audio.shape and np.isfinite(output).all()
        durations[index] = (finished - began) / 1e6
        missed += finished > ready_at + stride_ns
    return {
        "host": "Spotify Pedalboard", "mode": "synthetic callback deadlines with no audio device",
        "sample_rate_hz": sample_rate, "block_frames": block, "channels": 2,
        "duration_seconds": round((time.monotonic_ns() - start) / 1e9, 3),
        "processed_blocks": periods, "missed_callback_deadlines": missed,
        "p99_host_process_ms": round(float(np.percentile(durations, 99)), 6),
        "max_host_process_ms": round(float(np.max(durations)), 6),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", type=Path)
    parser.add_argument("--timed-seconds", type=int)
    parser.add_argument("--rate", type=int, default=48_000)
    parser.add_argument("--block", type=int, default=512)
    args = parser.parse_args()
    if args.timed_seconds is not None and (args.rate < 8_000 or args.block < 32 or args.timed_seconds < 1):
        parser.error("Choose valid sample rate, block size, and positive timed duration.")
    result = (compare(args.module) if args.timed_seconds is None else
              timed_host_pilot(args.module, args.rate, args.block, args.timed_seconds))
    print(json.dumps(result, indent=2))
