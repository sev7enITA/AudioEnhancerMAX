"""Export and verify the exact files bound by a signed Studio listening decision."""
import argparse
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from app.services import project_studio, studio_comparison, studio_file_identity

RECEIPT = "listening-decision.json"
REPORT = "report.json"
JSON_LIMIT = 1024 * 1024
WAV_LIMIT = studio_comparison.MAX_PASSAGE_SECONDS * project_studio.RATE * 2 * 3 + 65536
MEMBERS = {RECEIPT: 65536, REPORT: JSON_LIMIT,
           **{f"{variant}.wav": WAV_LIMIT for variant in studio_comparison.VARIANTS}}
ZIP_LIMIT = sum(MEMBERS.values()) + 65536
FINGERPRINT = re.compile(r"[a-f0-9]{64}")


@contextmanager
def _read_file(path: Path, limit: int):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if path.is_symlink():
        raise ValueError("Choose the original evidence file.")
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= limit:
            raise ValueError("The evidence file exceeds the supported bounds or is unavailable.")
        yield stream
        after = os.fstat(stream.fileno())
        if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("An evidence file changed while it was read.")


def _unique_pairs(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("An evidence record has a duplicate JSON field.")
    return fields


def _record(bytes_: bytes) -> dict:
    record = json.loads(bytes_, object_pairs_hook=_unique_pairs)
    if not isinstance(record, dict):
        raise ValueError("An evidence record has an invalid JSON structure.")
    return record


def _verify_claim(archive: ZipFile) -> tuple[dict, str]:
    envelope = _record(archive.read(RECEIPT))
    schema = studio_comparison.REVIEW_SCHEMA
    if (set(envelope) != {"schema", "claim", "signature"} or envelope["schema"] != schema
            or not isinstance(envelope["claim"], dict)):
        raise ValueError("The package has no supported listening decision.")
    claim = envelope["claim"]
    signer = studio_file_identity.verify(envelope["signature"], [schema, claim])
    if (claim.get("decision") not in ("revision-accepted", "needs-work", "inconclusive")
            or claim.get("reviewer_identity") != "self-declared"):
        raise ValueError("The package has no supported listening decision.")
    report_bytes = archive.read(REPORT)
    if sha256(report_bytes).hexdigest() != claim.get("comparison_sha256"):
        raise ValueError("The comparison report differs from the signed decision.")

    report = _record(report_bytes)
    shared = ("project_id", "comparison_id", "first_frame", "end_frame_exclusive", "sample_rate_hz", "channel")
    if (report.get("schema") != "audioenhancermax.studio-comparison/v1"
            or any(field not in claim or claim[field] != report.get(field) for field in shared)
            or not isinstance(claim.get("audio_sha256"), dict) or not isinstance(report.get("files"), dict)
            or set(claim["audio_sha256"]) != set(studio_comparison.VARIANTS)
            or set(report["files"]) != set(studio_comparison.VARIANTS)):
        raise ValueError("The package has no supported comparison report.")
    for variant in studio_comparison.VARIANTS:
        name = f"{variant}.wav"
        evidence = report["files"][variant]
        if (not isinstance(evidence, dict) or evidence.get("path") != name
                or archive.getinfo(name).file_size != evidence.get("bytes")):
            raise ValueError(f"The {variant} WAV does not match the comparison report.")
        with archive.open(name) as audio:
            digest = file_digest(audio, "sha256").hexdigest()
        if digest != claim["audio_sha256"][variant] or digest != evidence.get("sha256"):
            raise ValueError(f"The {variant} WAV does not match the signed decision.")
    return claim, signer


def verify_package(path: Path, expected_signer: str | None = None) -> dict:
    if expected_signer is not None and not FINGERPRINT.fullmatch(expected_signer):
        raise ValueError("Provide the independently obtained SHA-256 key fingerprint.")
    try:
        with _read_file(path, ZIP_LIMIT) as stream, ZipFile(stream) as archive:
            entries = archive.infolist()
            if (len(entries) != len(MEMBERS) or {item.filename for item in entries} != MEMBERS.keys()
                    or any(item.compress_type != ZIP_STORED or item.flag_bits & 1
                           or item.compress_size != item.file_size
                           or not 1 <= item.file_size <= MEMBERS[item.filename] for item in entries)):
                raise ValueError("Select an exported Studio listening evidence ZIP with exactly five bounded files.")
            claim, signer = _verify_claim(archive)
    except (BadZipFile, UnicodeError, RecursionError, RuntimeError) as error:
        raise ValueError("The listening evidence ZIP could not be verified.") from error
    key_trust = "unconfirmed"
    if expected_signer is not None:
        key_trust = "expected-key-matched" if expected_signer == signer else "expected-key-mismatch"
    return {
        "schema": "audioenhancermax.studio-listening-package-verification/v1",
        "scope": "exact-report-and-wav-digests",
        "signature": "valid", "signer_sha256": signer, "key_trust": key_trust,
        "comparison_report": "matches", "audio": {variant: "matches" for variant in studio_comparison.VARIANTS},
        "decision": claim.get("decision"), "reviewer_identity": "self-declared",
    }


def create_package(root: Path, output: Path) -> None:
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name, limit in MEMBERS.items():
            with _read_file(root / name, limit) as source, archive.open(name, "w") as destination:
                # Bound copying even if a local file grows after its size check.
                remaining = limit
                while chunk := source.read(min(remaining + 1, 1024 * 1024)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        raise ValueError("An evidence file changed while the ZIP was created.")
                    destination.write(chunk)
    verify_package(output)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--expect-signer", type=str.lower)
    args = parser.parse_args(arguments)
    try:
        result = verify_package(args.package, args.expect_signer)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Listening evidence could not be verified: {error.strerror if isinstance(error, OSError) else error}\n")
    print(json.dumps(result, indent=2))
    return int(result["key_trust"] == "expected-key-mismatch")
