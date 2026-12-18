#!/usr/bin/env python3
"""Read-only verifier for an AudioEnhancerMAX F01 package on a local POSIX volume."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

VERSION = "0.1.0"
SCHEMA = "audioenhancermax.verified-copy/v1"
DOMAIN = b"audioenhancermax.verified-copy.receipt/v1\n"
STAGES = ("finder-source-opened", "copy-readback-verified", "receipt-issued")
CLOCK = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{1,9}(?:Z|[+-][0-9]{2}:[0-9]{2})")
SHA256 = re.compile(r"[0-9a-f]{64}")
AUDIO = re.compile(r"Audio\.[a-z0-9]{1,24}")
MAX_RECEIPT_BYTES = 64 * 1024
BLOCK = 1024 * 1024


class ChangedFile(ValueError):
    """The named file is not the same stable object that was opened."""


class InvalidReceipt(ValueError):
    """The selected evidence uses an unsupported or malformed receipt."""


def _state(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def _stable_file(parent, name):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
        initial = os.fstat(stream.fileno())
        if not stat.S_ISREG(initial.st_mode):
            raise OSError("Only regular evidence files are supported.")
        yield stream, initial.st_size
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if _state(initial) != _state(current) or _state(initial) != _state(os.fstat(stream.fileno())):
            raise ChangedFile(name)


def _records(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidReceipt("Duplicate JSON field.")
        result[key] = value
    return result


def _object(raw):
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=_records)
    if not isinstance(record, dict):
        raise InvalidReceipt("Expected a JSON record.")
    return record


def _hex_digest(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def _receipt(parent):
    with _stable_file(parent, "Receipt.json") as (stream, size):
        if not 0 < size <= MAX_RECEIPT_BYTES:
            raise InvalidReceipt("Receipt size.")
        raw = stream.read(MAX_RECEIPT_BYTES + 1)
        if size != len(raw):
            raise ChangedFile("Receipt.json")
    return _object(raw), hashlib.sha256(raw).hexdigest()


def _verify_signature(envelope):
    if envelope["algorithm"] != "Ed25519":
        raise InvalidSignature()
    key = base64.b64decode(envelope["publicKey"], validate=True)
    payload = base64.b64decode(envelope["payload"], validate=True)
    signature = base64.b64decode(envelope["signature"], validate=True)
    Ed25519PublicKey.from_public_bytes(key).verify(signature, DOMAIN + payload)
    return payload, hashlib.sha256(key).hexdigest()


def _asset(fields):
    size, digest = fields["bytes"], fields["sha256"]
    if type(size) is not int or not 0 <= size <= 2**63 - 1 or not _hex_digest(digest):
        raise InvalidReceipt("Invalid signed artifact.")
    return size, digest


def _custody(raw):
    receipt = _object(raw)
    if (receipt["schema"] != SCHEMA or receipt["sourceAccess"] != "read-only"
            or receipt["scope"] != "data-fork-bytes" or receipt["clock"] != "local-system-clock"):
        raise InvalidReceipt("Unsupported custody scope.")
    if not all(isinstance(receipt[field], str) for field in ("appVersion", "appBuild", "sourceDisplayName")):
        raise InvalidReceipt("Invalid receipt metadata.")
    acquisition_id = str(UUID(receipt["acquisitionID"])).upper()
    name = receipt["copyFilename"]
    copy = _asset(receipt["copy"])
    if not AUDIO.fullmatch(name) or copy != _asset(receipt["source"]):
        raise InvalidReceipt("Invalid copy binding.")
    events = receipt["events"]
    if not isinstance(events, list) or len(events) != len(STAGES):
        raise InvalidReceipt("Unexpected number of custody events.")
    previous = None
    for sequence, (event, stage) in enumerate(zip(events, STAGES), 1):
        instant = event["recordedAt"]
        if (type(event["sequence"]) is not int or event["sequence"] != sequence or event["action"] != stage
                or not CLOCK.fullmatch(instant) or event.get("previousSHA256") != previous):
            raise InvalidReceipt("Unexpected custody event.")
        datetime.fromisoformat(instant.replace("Z", "+00:00"))
        canonical = {"action": stage, "recordedAt": instant, "sequence": sequence}
        if previous is not None:
            canonical["previousSHA256"] = previous
        payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        previous = hashlib.sha256(payload).hexdigest()
    return acquisition_id, name, copy


def _audio_matches(parent, name, size, digest):
    try:
        with _stable_file(parent, name) as (stream, measured_size):
            if measured_size != size:
                return False
            hash_value = hashlib.sha256()
            remaining = size
            while remaining:
                chunk = stream.read(min(BLOCK, remaining))
                if not chunk:
                    return False
                hash_value.update(chunk)
                remaining -= len(chunk)
            return not stream.read(1) and hash_value.hexdigest() == digest
    except ChangedFile:
        return False


def assess(directory: Path, expected_signer: str | None = None) -> dict:
    report = {"schema": SCHEMA, "integrity": "unchecked", "signature": "unchecked",
              "custodyChain": "unchecked", "signerTrust": "unchecked"}
    try:
        folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return dict(report, problem="package-unavailable")
    try:
        return _assess_open(folder, expected_signer, report)
    finally:
        os.close(folder)


def _assess_open(folder, expected, report):
    try:
        envelope, receipt_digest = _receipt(folder)
    except OSError:
        return dict(report, problem="receipt-unavailable")
    except (ValueError, RecursionError):
        return dict(report, signature="invalid", problem="receipt-invalid")
    report["receiptSHA256"] = receipt_digest
    try:
        payload, signer = _verify_signature(envelope)
    except (InvalidSignature, KeyError, TypeError, ValueError):
        return dict(report, signature="invalid", problem="signature-invalid")
    trust = ("unconfirmed" if expected is None else
             "expected-key-matched" if expected == signer else "expected-key-mismatch")
    report.update(signature="valid", signerSHA256=signer, signerTrust=trust)
    try:
        if envelope["signerSHA256"] != signer:
            raise InvalidReceipt("Signed key and declared fingerprint differ.")
        acquisition_id, name, (size, digest) = _custody(payload)
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return dict(report, custodyChain="invalid", problem="custody-invalid")
    report.update(custodyChain="valid", acquisitionID=acquisition_id, bytes=size, sha256=digest, eventsVerified=len(STAGES))
    try:
        report["integrity"] = "matches" if _audio_matches(folder, name, size, digest) else "mismatch"
    except OSError:
        report["integrity"] = "unavailable"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"AudioEnhancerMAX F01 verifier {VERSION}")
    parser.add_argument("package", type=Path)
    parser.add_argument("--expect-signer")
    args = parser.parse_args()
    expected = args.expect_signer.lower() if args.expect_signer is not None else None
    if expected is not None and not _hex_digest(expected):
        parser.error("--expect-signer must be a SHA-256 digest")
    report = assess(args.package, expected)
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(report["integrity"] != "matches" or report["signerTrust"] == "expected-key-mismatch")


if __name__ == "__main__":
    raise SystemExit(main())
