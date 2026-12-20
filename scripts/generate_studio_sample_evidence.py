"""Generate Home's demonstration measurements from the bundled PCM WAV."""

import argparse
import hashlib
import io
import json
import math
import struct
import wave
from pathlib import Path


MEDIA = Path(__file__).resolve().parents[1] / "frontend" / "media"
SOURCE = MEDIA / "studio-sample.wav"
MANIFEST = MEDIA / "studio-sample-evidence.json"
FULL_SCALE = 32768
ENVELOPE_BINS = 192
ONSET_THRESHOLD = 0.07


def sample_evidence(wav_bytes: bytes) -> dict:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("The Home sample must be 16-bit mono PCM.")
        rate = wav.getframerate()
        frame_count = wav.getnframes()
        samples = struct.unpack(f"<{frame_count}h", wav.readframes(frame_count))

    peak_frame = max(range(frame_count), key=lambda frame: abs(samples[frame]))
    peak = abs(samples[peak_frame])
    envelope = []
    for index in range(ENVELOPE_BINS):
        start = index * frame_count // ENVELOPE_BINS
        end = (index + 1) * frame_count // ENVELOPE_BINS
        envelope.append(round(max(map(abs, samples[start:end]), default=0) / FULL_SCALE, 5))

    # Annotate crossings of a fixed RMS threshold in 50 ms blocks.
    onsets = []
    active = False
    window = rate // 20
    for start in range(0, frame_count, window):
        block = samples[start:start + window]
        rms = math.sqrt(sum(sample * sample for sample in block) / len(block)) / FULL_SCALE
        if rms >= ONSET_THRESHOLD and not active:
            onsets.append(start)
        active = rms >= ONSET_THRESHOLD

    def marker(identifier, label, frame, detail, focus):
        return {
            "id": identifier,
            "label": label,
            "time_seconds": frame / rate,
            "frame": frame,
            "detail": detail,
            "focus": focus,
        }

    return {
        "schema": "audioenhancermax.studio-sample-evidence/v1",
        "source": SOURCE.name,
        "sha256": hashlib.sha256(wav_bytes).hexdigest(),
        "sample_rate_hz": rate,
        "channels": 1,
        "frame_count": frame_count,
        "duration_seconds": frame_count / rate,
        "sample_peak_dbfs": round(20 * math.log10(peak / FULL_SCALE), 2) if peak else None,
        "full_scale_samples": sum(sample in (-FULL_SCALE, FULL_SCALE - 1) for sample in samples),
        "envelope": envelope,
        "markers": [
            marker("first-transient", "First transient", onsets[0],
                   "First 50 ms block above the sample’s onset threshold.", "signal"),
            marker("sample-peak", "Sample peak", peak_frame,
                   "Frame with the largest absolute PCM amplitude.", "levels"),
            marker("last-transient", "Last transient", onsets[-1],
                   "Final onset before the decay at the end of the sample.", "signal"),
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify the checked-in manifest.")
    options = parser.parse_args()
    generated = json.dumps(sample_evidence(SOURCE.read_bytes()), indent=2, ensure_ascii=False) + "\n"
    if options.check:
        if not MANIFEST.exists() or MANIFEST.read_text(encoding="utf-8") != generated:
            parser.exit(1, "The Home sample evidence is out of date. Rerun the generator.\n")
        print("Home sample evidence matches the bundled WAV.")
    else:
        MANIFEST.write_text(generated, encoding="utf-8")


if __name__ == "__main__":
    main()
