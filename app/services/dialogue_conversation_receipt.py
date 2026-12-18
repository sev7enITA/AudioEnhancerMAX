"""Sign and verify a local Dialogue conversation report."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from app.config import DATA_DIR
from app.services import studio_file_identity

REPORT_SCHEMA = "aemax.dialogue-conversation.v1"
SIGNING_DOMAIN = "audioenhancermax.dialogue-conversation-receipt/v1"
KEY_DIRECTORY = DATA_DIR / "dialogue-conversation-key"
MAX_BYTES = 256 * 1024
FINGERPRINT = re.compile(r"[a-f0-9]{64}")


def sign(report: dict) -> dict:
    key = studio_file_identity.signing_key(KEY_DIRECTORY)
    return {**report, "receipt_signature": studio_file_identity.sign(key, [SIGNING_DOMAIN, report])}


def verify_file(path: Path, expected_signer: str | None = None) -> dict:
    if path.is_symlink():
        raise ValueError("Choose a regular conversation report JSON file.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Choose a regular conversation report JSON file.")
        raw = stream.read(MAX_BYTES + 1)
    return verify_bytes(raw, expected_signer)


def verify_bytes(raw: bytes, expected_signer: str | None = None) -> dict:
    if expected_signer is not None and not FINGERPRINT.fullmatch(expected_signer):
        raise ValueError("Provide the independently obtained SHA-256 key fingerprint.")
    if not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("Choose a conversation report JSON file up to 256 KiB.")
    try:
        report = json.loads(raw, object_pairs_hook=studio_file_identity.unique_fields)
        if not isinstance(report, dict) or report.get("schema") != REPORT_SCHEMA:
            raise ValueError("Choose an AudioEnhancerMAX conversation report.")
        proof = report.pop("receipt_signature", None)
        if proof is None:
            raise ValueError("This conversation report has no signature.")
        try:
            fingerprint = studio_file_identity.verify(proof, [SIGNING_DOMAIN, report])
        except ValueError as error:
            raise ValueError("The signature could not verify the conversation report.") from error
    except (UnicodeError, RecursionError) as error:
        raise ValueError("The conversation report has an invalid JSON structure.") from error
    trust = "unconfirmed"
    if expected_signer is not None:
        trust = "expected-key-matched" if fingerprint == expected_signer else "expected-key-mismatch"
    return {
        "schema": "audioenhancermax.dialogue-conversation-verification/v1",
        "scope": "signed-conversation-report",
        "file_sha256": sha256(raw).hexdigest(),
        "signature": "valid",
        "signer_sha256": fingerprint,
        "expected_signer_sha256": expected_signer,
        "key_trust": trust,
    }


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--expect-signer", type=str.lower)
    options = parser.parse_args(arguments)
    try:
        result = verify_file(options.report, options.expect_signer)
    except (OSError, ValueError) as error:
        message = error.strerror if isinstance(error, OSError) else str(error)
        parser.exit(1, f"Conversation report could not be verified: {message}\n")
    print(json.dumps(result, indent=2))
    return int(result["key_trust"] == "expected-key-mismatch")
