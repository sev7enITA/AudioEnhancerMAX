"""Portable, signed evidence of the current application environment."""
from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
import platform
import plistlib
import re
import sys

from app.config import (
    BUNDLED_WHISPER_MODEL_FILES,
    DATA_DIR,
    RESOURCE_DIR,
    SOURCE_BASE_DIR,
    bundled_whisper_model_available,
)
from app.offline_policy import unix_socket_denial_observed
from app.services import studio_file_identity
from app.services.capability_registry import get_capability_registry
from app.services.runtime_settings import offline_profile_active, load_runtime_settings

SCHEMA = "audioenhancermax.offline-inventory/v1"
LIMIT = 256 * 1024


def _notice(name: str) -> dict:
    paths = (RESOURCE_DIR / name, SOURCE_BASE_DIR / "packaging/macos" / name)
    for path in paths:
        try:
            with path.open("rb") as stream:
                return {"name": name, "status": "present", "sha256": file_digest(stream, "sha256").hexdigest()}
        except OSError:
            continue
    return {"name": name, "status": "absent", "sha256": None}


def _models(distribution: str) -> list:
    transcription = {
        "id": "faster-whisper-medium",
        "status": "bundled-files-present" if bundled_whisper_model_available() else "local-cache-unchecked",
        "integrity": "presence-only",
    }
    if distribution != "direct":
        return [transcription]

    from app.services import expressive_voice
    from app.services.conversation_engine import ASR_NAME, ASR_REVISION, ASR_WEIGHTS

    base = RESOURCE_DIR / "models" / ASR_NAME
    manifest = expressive_voice.manifest()
    return [
        transcription,
        {
            "id": ASR_NAME,
            "status": "bundled-files-present" if all((base / name).is_file()
                                                    for name in BUNDLED_WHISPER_MODEL_FILES)
            else "local-cache-unchecked",
            "expected_revision": ASR_REVISION,
            "expected_weights_sha256": ASR_WEIGHTS,
            "integrity": "checked-when-loaded",
        },
        {
            "id": manifest["model"],
            "status": "runtime-and-files-present" if expressive_voice.is_available() else "not-ready",
            "expected_revision": manifest["revision"],
            "integrity": "presence-and-size",
        },
        {
            "id": expressive_voice.PAOLA_MODEL,
            "status": "runtime-and-files-present" if expressive_voice.continuity_available() else "not-ready",
            "expected_revision": expressive_voice.PAOLA_REVISION,
            "integrity": "presence-only",
        },
    ]


def _source_provenance() -> dict:
    absent = {"revision": None, "worktree": "unavailable", "origin": None}
    if sys.platform != "darwin" or not getattr(sys, "frozen", False):
        return absent
    info = Path(sys.executable).resolve().parents[1] / "Info.plist"
    try:
        with info.open("rb") as stream:
            observed = plistlib.load(stream)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return absent
    revision, state = observed.get("AEMAXSourceRevision"), observed.get("AEMAXSourceState")
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{40}", revision) or state not in ("clean", "with-changes"):
        return absent
    return {"revision": revision, "worktree": state, "origin": "build-time-git-status"}


def snapshot(*, version: str, build: str, channel: str) -> dict:
    import av

    capabilities = get_capability_registry()
    offline = offline_profile_active()
    policy = load_runtime_settings()
    inventory = {
        "schema": SCHEMA,
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "application": {"version": version, "build": build, "channel": channel,
                        "distribution": capabilities["distribution"]},
        "source_provenance": _source_provenance(),
        "offline_policy_probe": {
            "test": "same-process-unix-socket-connect",
            "result": ("not-requested" if not offline else
                       "denied" if unix_socket_denial_observed() else "unconfirmed"),
        },
        "platform": {"family": platform.system(), "architecture": platform.machine(),
                     "macos_version": platform.mac_ver()[0] or None},
        "policy": {
            "launch_profile": "offline" if offline else "standard",
            "effective_permissions": policy,
            "egress_measurement": "not-performed-by-inventory",
        },
        "engines": {name: {key: engine.get(key) for key in ("id", "available", "mode", "version", "fallback")}
                    for name, engine in capabilities["engines"].items()},
        "models": _models(capabilities["distribution"]),
        "components": {
            "pyav": av.__version__,
            "ffmpeg_libraries": {name: list(numbers) for name, numbers in av.library_versions.items()},
        },
        "notices": [_notice(name) for name in (
            "THIRD_PARTY_NOTICES.md", "licenses/c2pa/LICENSE-APACHE",
            "licenses/c2pa/Python-LICENSE-MIT", "licenses/c2pa/Rust-LICENSE-MIT",
        )],
    }
    key = studio_file_identity.signing_key(DATA_DIR / "offline-inventory-key")
    return {"inventory": inventory, "signature": studio_file_identity.sign(key, [SCHEMA, inventory])}


def verify(document: dict, expected_fingerprint: str = "") -> dict:
    if (not isinstance(document, dict) or set(document) != {"inventory", "signature"}
            or not isinstance(document["inventory"], dict) or document["inventory"].get("schema") != SCHEMA):
        raise ValueError("This file is not an AudioEnhancerMAX offline inventory.")
    fingerprint = studio_file_identity.verify(document["signature"], [SCHEMA, document["inventory"]])
    return {"signature": "valid", "fingerprint": fingerprint,
            "trust": ("fingerprint-mismatch" if fingerprint != expected_fingerprint.strip().lower()
                      else "fingerprint-matched") if expected_fingerprint else "not-established"}


def _unique_pairs(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("The inventory contains an ambiguous JSON field.")
        values[key] = value
    return values


def verify_file(path: Path, expected_fingerprint: str = "") -> dict:
    with path.open("rb") as handle:
        raw = handle.read(LIMIT + 1)
    if not raw or len(raw) > LIMIT:
        raise ValueError("Open a signed inventory JSON file up to 256 KiB.")
    return verify(json.loads(raw, object_pairs_hook=_unique_pairs), expected_fingerprint)


def main(arguments: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Verify an AudioEnhancerMAX inventory locally.")
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--fingerprint", default="", help="Optional trusted signer fingerprint from a separate channel")
    options = parser.parse_args(arguments)
    try:
        result = verify_file(options.inventory, options.fingerprint)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, indent=2))
    return 2 if result["trust"] == "fingerprint-mismatch" else 0


if __name__ == "__main__":
    raise SystemExit(main())
