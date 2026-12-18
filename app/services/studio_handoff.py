"""Inventory voice-rights evidence for the media a Studio project ZIP carries."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory

from pydantic import Field, StrictBool, field_validator

from app.release import APP_BUILD, APP_VERSION
from app.services.artifact_store import atomic_json
from app.services import dialogue_governance, project_studio as studio, studio_file_identity

SCHEMA = "audioenhancermax.studio-reviewer-preflight/v1"
DELIVERY = "audioenhancermax.studio-reviewer-delivery/v1"
HEX = re.compile(r"[a-f0-9]{64}")


class ReviewerDelivery(studio.StudioModel):
    recipient_reference: str = Field(min_length=1, max_length=80)
    authorization_reference: str = Field(min_length=1, max_length=256)
    disclosure_reviewed: StrictBool

    @field_validator("recipient_reference", "authorization_reference")
    @classmethod
    def printable(cls, entered: str) -> str:
        value = entered.strip()
        if not value or not value.isprintable():
            raise ValueError("Enter a printable reference.")
        return value


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()



def preflight(project: dict) -> dict:
    by_asset = {}
    muted = {track["id"] for track in project["tracks"] if track["muted"]}
    for clip in project["clips"]:
        review = clip.get("dialogue_review") or {}
        by_asset.setdefault(clip["asset_id"], []).append({
            "clip_id": clip["id"], "included_in_mix": clip["track_id"] not in muted,
            "studio_review": review.get("decision", "unreviewed"),
            "review_binding_sha256": review.get("binding_sha256"),
        })

    entries = []
    for asset in project["assets"]:
        if not asset.get("dialogue"):
            continue
        take = asset["dialogue"]["take"]
        provenance = take.get("governance") or {}
        declaration = provenance.get("voice_license")
        license_record = dialogue_governance.voice_license(declaration)
        reference = license_record.get("reference")
        try:
            studio.checked_pcm(project["id"], asset)
            integrity = "matches" if asset.get("pcm_sha256") else "prepared-fingerprint-unrecorded"
        except OSError:
            integrity = "unavailable-or-changed"
        clips = by_asset.get(asset["id"], [])
        holds = []
        if not declaration:
            holds.append("voice-license-unrecorded")
        elif declaration["scope"] != "distribution":
            holds.append("scope-does-not-declare-distribution")
        if integrity != "matches":
            holds.append("local-source-integrity-unavailable")
        entries.append({
            "asset_id": asset["id"], "source_sha256": asset["sha256"],
            "prepared_pcm_sha256": asset.get("pcm_sha256"), "source_integrity": integrity,
            "source_origin": take.get("origin"),
            "render_binding_sha256": provenance.get("binding_sha256"),
            "model": dialogue_governance.model_evidence(take["voice"]),
            "scope": license_record.get("scope"), "license_status": license_record["status"],
            "license_reference_sha256": _digest_text(reference) if reference else None,
            "clips": clips, "hold_reasons": holds,
        })
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    return {
        "schema": SCHEMA, "app_version": APP_VERSION, "app_build": APP_BUILD,
        "project_id": project["id"], "revision": project["revision"], "checked_at": studio.now(),
        "document_sha256": hashlib.sha256(studio_file_identity.canonical(document)).hexdigest(),
        "package_scope": "all-project-assets", "packaged_assets": len(project["assets"]),
        "scope": "generated-voice-declarations-and-local-audio-integrity",
        "voice_assets_checked": len(entries),
        "status": ("hold" if any(item["hold_reasons"] for item in entries)
                   else "ready-for-rights-review" if entries else "no-generated-voice"),
        "recipient_authorization": "not-recorded",
        "operator_action": "review-gate-only",
        "entries": entries,
    }


def prepare_delivery(project: dict, declaration: ReviewerDelivery, output: Path, identity: str, progress) -> dict:
    if not declaration.disclosure_reviewed:
        raise ValueError("Confirm that the intended recipient may receive the complete Studio package.")
    evidence = preflight(project)
    if evidence["status"] == "hold":
        raise ValueError("Resolve the generated voice holds before preparing a reviewer delivery.")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".reviewer-", dir=output) as temp:
        stage = Path(temp)
        result = studio.consolidate(project, stage / "project.zip", lambda fraction: progress(fraction * 0.9))
        evidence_identity = hashlib.sha256(studio_file_identity.canonical(evidence)).hexdigest()
        claim = {
            "package_sha256": result["sha256"],
            "package_bytes": (stage / "project.zip").stat().st_size,
            "project_revision": evidence["revision"],
            "document_sha256": evidence["document_sha256"],
            "scope": "complete-studio-project",
            "packaged_assets": evidence["packaged_assets"],
            "generated_voice_sources": evidence["voice_assets_checked"],
            "preflight_sha256": evidence_identity,
            "voice_scope": evidence["status"],
            "authorization": "operator-declared",
            "recipient_reference_sha256": _digest_text(declaration.recipient_reference),
            "authorization_reference_sha256": _digest_text(declaration.authorization_reference),
            "time_basis": "local-system-clock",
            "issued_at": studio.now(),
            "app": {"version": APP_VERSION, "build": APP_BUILD},
        }
        key = studio_file_identity.signing_key(studio.studio_root() / "identity-signing")
        receipt = {"schema": DELIVERY, "claim": claim, "signature": studio_file_identity.sign(key, [DELIVERY, claim])}
        atomic_json(stage / "receipt.json", receipt)
        atomic_json(stage / "internal-preflight.json", evidence)
        stage.rename(output / f"{identity}-reviewer")
    return {"extension": "zip", "sha256": result["sha256"], "revision": evidence["revision"],
            "packaged_assets": evidence["packaged_assets"]}


def _verify_receipt(path: Path) -> tuple[dict, str, str]:
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 1 <= before.st_size <= 64 * 1024:
            raise ValueError("Choose a signed Studio reviewer receipt up to 64 KiB.")
        raw = stream.read(64 * 1024 + 1)
        if (len(raw) != before.st_size or _file_state(before) != _file_state(os.fstat(stream.fileno()))
                or _file_state(before) != _file_state(path.stat(follow_symlinks=False))):
            raise OSError("The Studio reviewer receipt changed during the check.")

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("The reviewer receipt contains ambiguous JSON fields.")
        return result

    receipt = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(receipt, dict) or set(receipt) != {"schema", "claim", "signature"} or receipt["schema"] != DELIVERY:
        raise ValueError("Choose a signed Studio reviewer delivery receipt.")
    claim = receipt["claim"]
    if (not isinstance(claim, dict) or type(claim.get("package_bytes")) is not int
            or not 1 <= claim["package_bytes"] <= 4 * 1024**3 + 32 * 1024**2
            or not isinstance(claim.get("package_sha256"), str) or not HEX.fullmatch(claim["package_sha256"])):
        raise ValueError("The receipt has an invalid or unsupported package fingerprint.")
    signer = studio_file_identity.verify(receipt["signature"], [DELIVERY, claim])
    return claim, signer, hashlib.sha256(raw).hexdigest()


def _file_state(record: os.stat_result) -> tuple:
    return record.st_dev, record.st_ino, record.st_mode, record.st_size, record.st_mtime_ns, record.st_ctime_ns


@contextmanager
def checked_delivery(receipt: Path, package: Path):
    claim, signer, receipt_digest = _verify_receipt(receipt)
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(package, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise OSError("Choose a regular Studio project ZIP.")
        if before.st_size != claim["package_bytes"]:
            matches = False
        else:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            matches = digest == claim["package_sha256"]
        stream.seek(0)
        yield claim, signer, receipt_digest, matches, stream
        if (_file_state(before) != _file_state(os.fstat(stream.fileno()))
                or _file_state(before) != _file_state(package.stat(follow_symlinks=False))):
            raise OSError("The Studio package changed during the check.")


def verify_delivery(receipt: Path, package: Path, expected_signer: str | None = None) -> dict:
    with checked_delivery(receipt, package) as (_, signer, _, matches, _):
        return {"signature": "valid", "signer_sha256": signer,
                "key_trust": ("unconfirmed" if expected_signer is None else
                              "expected-key-matched" if expected_signer == signer else "expected-key-mismatch"),
                "package_integrity": "matches" if matches else "mismatch"}


def main(arguments: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Verify a local Studio reviewer delivery and receipt.")
    parser.add_argument("receipt", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("--expect-signer")
    options = parser.parse_args(arguments)
    signer = options.expect_signer.lower() if options.expect_signer else None
    if options.expect_signer is not None and (signer is None or not HEX.fullmatch(signer)):
        parser.error("--expect-signer requires a SHA-256 digest")
    try:
        result = verify_delivery(options.receipt, options.package, signer)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(1, f"Reviewer delivery could not be verified: {error.strerror if isinstance(error, OSError) else error}.\n")
    print(json.dumps(result, indent=2))
    return int(result["package_integrity"] != "matches" or result["key_trust"] == "expected-key-mismatch")
