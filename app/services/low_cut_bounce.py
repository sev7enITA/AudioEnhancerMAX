"""Reproduce the fixed-setting Low Cut DSP and sign its bounded comparison."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import file_digest
import json
import math
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess

import numpy as np
from scipy.signal import lfilter
import soundfile as sf

from app.config import DATA_DIR
from app.release import APP_BUILD, APP_VERSION
from app.services import studio_file_identity


SCHEMA = "audioenhancermax.low-cut-bounce/v1"
PLUGIN_ID = "com.fabriziodegni.audioenhancermax.vst3.lowcut"
PROCESSOR_ID = "E94BF69154FA4A4E87FB09B5AA8C1250"
SUPPORTED_PLUGIN_VERSIONS = {"0.1.0", "0.1.1", "0.1.2", "0.1.3"}
HEX_DIGEST = re.compile(r"[a-f0-9]{64}")
CUTOFFS = (0, 35, 70, 100)
BLOCK = 65536
MAX_FILE = 4 * 1024**3 + 32 * 1024**2
WAVE_TYPES = {"WAV", "WAVEX", "RF64"}
BOUNCE_TOLERANCE = {"PCM_16": 2 / 32768, "PCM_24": 4 / 8388608,
                    "PCM_32": 3e-7, "FLOAT": 3e-7, "DOUBLE": 3e-7}


def _state(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _read_stable(path: Path, limit: int = MAX_FILE):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        initial = os.fstat(stream.fileno())
        if not stat.S_ISREG(initial.st_mode) or not 1 <= initial.st_size <= limit:
            raise ValueError("Choose a regular file within the supported size.")
        yield stream
        if (_state(initial) != _state(os.fstat(stream.fileno()))
                or _state(initial) != _state(path.stat(follow_symlinks=False))):
            raise ValueError("A selected file changed during verification.")


def _signed_bundle(bundle: Path) -> dict:
    if bundle.is_symlink() or bundle.suffix.lower() != ".vst3":
        raise ValueError("Choose the local AudioEnhancerMAX Low Cut VST3 bundle.")
    root = bundle / "Contents"
    with (
        _read_stable(root / "Info.plist", 128 * 1024) as manifest,
        _read_stable(root / "Resources/moduleinfo.json", 128 * 1024) as descriptor,
        _read_stable(root / "MacOS/AudioEnhancerMAX Low Cut") as binary,
    ):
        info = plistlib.load(manifest)
        version = info.get("CFBundleShortVersionString")
        if (info.get("CFBundleIdentifier") != PLUGIN_ID
                or not isinstance(version, str) or version not in SUPPORTED_PLUGIN_VERSIONS
                or info.get("AEMAXProcessorID") != PROCESSOR_ID
                or info.get("CFBundleExecutable") != "AudioEnhancerMAX Low Cut"):
            raise ValueError("This bundle does not declare the supported Low Cut pilot version.")
        module_hash = file_digest(descriptor, "sha256").hexdigest()
        fingerprint = file_digest(binary, "sha256").hexdigest()
        checked = subprocess.run(
            ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle.absolute())],
            capture_output=True, timeout=15, check=False,
        )
        if checked.returncode:
            raise ValueError("The VST3 bundle failed local macOS code-signature verification.")
        identity = subprocess.run(
            ["/usr/bin/codesign", "-dv", "--verbose=4", str(bundle.absolute())],
            capture_output=True, timeout=15, text=True, check=True,
        )
    cdhash = re.search(r"^CDHash=([a-f0-9]{40})$", identity.stderr, re.MULTILINE)
    team = re.search(r"^TeamIdentifier=([A-Z0-9]{10})$", identity.stderr, re.MULTILINE)
    if not cdhash:
        raise ValueError("The VST3 code directory fingerprint is unavailable.")
    return {"bundle_id": PLUGIN_ID, "version": version,
            "processor_id": PROCESSOR_ID, "binary_sha256": fingerprint,
            "moduleinfo_sha256": module_hash, "code_directory_hash": cdhash[1],
            "team_id": team[1] if team else None}


def _whole_hash(stream) -> str:
    stream.seek(0)
    value = file_digest(stream, "sha256").hexdigest()
    stream.seek(0)
    return value


def _reference_trim(db: float) -> float:
    encoded = math.floor(((db + 18) / 24) * 65536 + 0.5)
    return 10 ** ((-18 + 24 * encoded / 65536) / 20)


def _compare(dry_path: Path, wet_path: Path, cutoff: int, gain_db: float) -> dict:
    with _read_stable(dry_path) as input_file, _read_stable(wet_path) as bounce_file:
        digests = {key: _whole_hash(handle) for key, handle in (("input", input_file), ("bounce", bounce_file))}
        with sf.SoundFile(input_file) as dry, sf.SoundFile(bounce_file) as wet:
            geometry = (dry.samplerate, dry.channels, dry.frames)
            if (dry.format not in WAVE_TYPES or wet.format not in WAVE_TYPES
                    or wet.subtype not in BOUNCE_TOLERANCE or dry.channels not in (1, 2)
                    or not 8_000 <= dry.samplerate <= 192_000 or dry.frames <= 0
                    or (wet.samplerate, wet.channels, wet.frames) != geometry):
                raise ValueError("Choose matching mono or stereo input and bounce WAVE files with the same sample rate and frames.")
            tolerance = BOUNCE_TOLERANCE[wet.subtype]
            coefficient = -math.expm1(-2 * math.pi * cutoff / dry.samplerate)
            gain = _reference_trim(gain_db)
            memory = np.zeros((1, dry.channels), dtype=np.float64)
            peak = rms_total = 0.0
            samples_checked = above_tolerance = 0
            for source in dry.blocks(blocksize=BLOCK, dtype="float64", always_2d=True):
                bounced = wet.read(len(source), dtype="float64", always_2d=True)
                if bounced.shape != source.shape or not np.isfinite(source).all() or not np.isfinite(bounced).all():
                    raise ValueError("The files must decode to equal, finite PCM blocks.")
                if coefficient:
                    low, memory = lfilter([coefficient], [1, coefficient - 1], source, axis=0, zi=memory)
                    source = source - low
                residual = source * gain - bounced
                peak = max(peak, float(np.max(np.abs(residual))))
                rms_total += float(np.sum(np.square(residual)))
                samples_checked += residual.size
                above_tolerance += int(np.count_nonzero(np.abs(residual) > tolerance))
            if samples_checked != geometry[1] * geometry[2] or not math.isfinite(rms_total):
                raise ValueError("The complete bounce could not be compared.")
            return {
                "files": digests,
                "audio": {"sample_rate_hz": geometry[0], "channels": geometry[1],
                          "frames": geometry[2], "bounce_subtype": wet.subtype},
                "measurement": {
                    "scope": "fixed-settings-full-length-pcm-replay",
                    "tolerance": tolerance,
                    "max_abs_error": peak,
                    "rms_error": math.sqrt(rms_total / samples_checked),
                    "samples_above_tolerance": above_tolerance,
                },
            }


def sign_bounce(bundle: Path, input_wav: Path, bounce_wav: Path, cutoff: int, gain: float, host: str) -> dict:
    if cutoff not in CUTOFFS or not -18 <= gain <= 6 or not host.strip() or not host.isprintable() or len(host) > 80:
        raise ValueError("Provide supported fixed Low Cut settings and a host identifier.")
    plugin = _signed_bundle(bundle)
    evidence = _compare(input_wav, bounce_wav, cutoff, gain)
    if evidence["measurement"]["samples_above_tolerance"]:
        raise ValueError("The bounce does not match the fixed-settings replay within tolerance.")
    claim = {"app": {"version": APP_VERSION, "build": APP_BUILD}, "plugin": plugin,
             "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "time_basis": "local-system-clock", "declared_host": host.strip(), "host_report_status": "operator-declared",
             "parameter_profile": "low-cut-0.1.0",
             "parameters": {"cutoff_hz": cutoff, "output_trim_db": gain, "bypass": False}, **evidence}
    key = studio_file_identity.signing_key(DATA_DIR / "low-cut-bounce-key")
    return {"schema": SCHEMA, "claim": claim, "signature": studio_file_identity.sign(key, [SCHEMA, claim])}


def _unique_pairs(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("The bounce receipt contains ambiguous JSON fields.")
    return record


def verify_bounce(receipt: Path, input_wav: Path, bounce_wav: Path, expected: str | None) -> dict:
    with _read_stable(receipt, 64 * 1024) as stream:
        record = json.load(stream, object_pairs_hook=_unique_pairs)
    if not isinstance(record, dict) or set(record) != {"schema", "claim", "signature"} or record["schema"] != SCHEMA:
        raise ValueError("Choose a signed Low Cut bounce receipt.")
    claim = record["claim"]
    signer = studio_file_identity.verify(record["signature"], [SCHEMA, claim])
    files = claim.get("files") if isinstance(claim, dict) else None
    if (not isinstance(files, dict) or set(files) != {"input", "bounce"}
            or any(not isinstance(value, str) or not HEX_DIGEST.fullmatch(value) for value in files.values())):
        raise ValueError("The receipt has no supported pair of file digests.")
    checked = {}
    for key, path in (("input", input_wav), ("bounce", bounce_wav)):
        with _read_stable(path) as stream:
            checked[key] = "matches" if _whole_hash(stream) == files[key] else "mismatch"
    return {"signature": "valid", "signer_sha256": signer, "files": checked,
            "key_trust": "unconfirmed" if expected is None else
            "expected-key-matched" if expected == signer else "expected-key-mismatch"}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    reproduce = sub.add_parser("sign")
    reproduce.add_argument("bundle", type=Path)
    reproduce.add_argument("input", type=Path)
    reproduce.add_argument("bounce", type=Path)
    reproduce.add_argument("--cutoff", type=int, choices=CUTOFFS, required=True)
    reproduce.add_argument("--trim-db", type=float, required=True)
    reproduce.add_argument("--host", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("receipt", type=Path)
    verify.add_argument("input", type=Path)
    verify.add_argument("bounce", type=Path)
    verify.add_argument("--expect-signer", type=str.lower)
    options = parser.parse_args(arguments)
    try:
        if options.action == "sign":
            result = sign_bounce(options.bundle, options.input, options.bounce,
                                 options.cutoff, options.trim_db, options.host)
            exit_code = 0
        else:
            if options.expect_signer is not None and not HEX_DIGEST.fullmatch(options.expect_signer):
                parser.error("--expect-signer requires a SHA-256 digest")
            result = verify_bounce(options.receipt, options.input, options.bounce, options.expect_signer)
            exit_code = int("mismatch" in result["files"].values() or result["key_trust"] == "expected-key-mismatch")
    except (OSError, RuntimeError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Low Cut bounce verification failed: {error.strerror if isinstance(error, OSError) else error}\n")
    print(json.dumps(result, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
