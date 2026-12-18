"""Return a local, signed review of clips from an exact Studio handoff."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from app.release import APP_BUILD, APP_VERSION
from app.services import project_studio as studio, studio_file_identity, studio_handoff

SCHEMA = "audioenhancermax.studio-reviewer-response/v1"
SCOPE = "dialogue-clip-listening-review"
DECISIONS = ("accepted", "needs-work", "held")
MANIFEST = "AudioEnhancerMAX Project/Project.json"
RESPONSE_LIMIT = 256 * 1024


def _fingerprint(value: str) -> str:
    value = value.strip().lower()
    if not studio_handoff.HEX.fullmatch(value):
        raise ValueError("Provide the independently obtained SHA-256 key fingerprint.")
    return value


def _handoff(receipt: Path, package: Path, sender: str) -> tuple[dict, dict]:
    sender = _fingerprint(sender)
    with studio_handoff.checked_delivery(receipt, package) as (claim, signer, receipt_sha, matches, stream):
        if signer != sender or not matches:
            raise ValueError("The handoff does not match the package and independently supplied sender key.")
        if claim.get("scope") != "complete-studio-project" or claim.get("authorization") != "operator-declared":
            raise ValueError("Select the signed receipt for a complete Studio handoff.")
        with ZipFile(stream) as archive:
            entries = archive.infolist()
            manifests = [entry for entry in entries if entry.filename == MANIFEST]
            if (len(entries) > 257 or len(manifests) != 1 or manifests[0].compress_type != ZIP_STORED
                    or not 1 <= manifests[0].file_size <= studio.MAX_PORTABLE_MANIFEST_BYTES):
                raise ValueError("The handoff has an invalid or oversized Studio project manifest.")
            manifest = json.loads(archive.read(manifests[0]), object_pairs_hook=studio_file_identity.unique_fields)
        if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
                or manifest.get("revision") != claim.get("project_revision")
                or not isinstance(manifest.get("assets"), list)
                or len(manifest["assets"]) != claim.get("packaged_assets")):
            raise ValueError("The project manifest does not match the signed handoff.")
        document = studio.StudioDocument.model_validate({key: manifest[key] for key in studio.StudioDocument.model_fields
                                                        if key in manifest})
        if len({clip.id for clip in document.clips}) != len(document.clips):
            raise ValueError("The Studio handoff contains duplicate clip identifiers.")
        voice_sources = {}
        for item in manifest["assets"]:
            if not isinstance(item, dict):
                raise ValueError("The Studio handoff has an invalid media inventory.")
            if item.get("dialogue"):
                identity, digest = item.get("id"), item.get("sha256")
                if (not isinstance(identity, str) or identity in voice_sources
                        or not isinstance(digest, str) or not studio_handoff.HEX.fullmatch(digest)):
                    raise ValueError("The Studio handoff has an invalid Dialogue source fingerprint.")
                voice_sources[identity] = digest
        if len(voice_sources) != claim.get("generated_voice_sources"):
            raise ValueError("The Dialogue source count differs from the signed handoff.")
        clips = {clip.id: {"clip_id": clip.id, "audio_sha256": voice_sources[clip.asset_id], "start": clip.start}
                 for clip in document.clips if clip.asset_id in voice_sources}
        return {
            "package_sha256": claim["package_sha256"], "delivery_receipt_sha256": receipt_sha,
            "sender_sha256": signer, "recipient_reference_sha256": claim.get("recipient_reference_sha256"),
            "project_revision": claim["project_revision"],
        }, clips


def make_response(receipt: Path, package: Path, sender: str, reviewer: str, decisions: dict) -> dict:
    delivery, clips = _handoff(receipt, package, sender)
    reviewer = reviewer.strip()
    if (not reviewer or len(reviewer) > 80 or not reviewer.isprintable()
            or sha256(reviewer.encode("utf-8")).hexdigest() != delivery["recipient_reference_sha256"]):
        raise ValueError("Use the recipient reference agreed for this signed delivery.")
    if not decisions or not decisions.keys() <= clips.keys() or any(value not in DECISIONS for value in decisions.values()):
        raise ValueError("Choose valid listening decisions for the Dialogue clips listed by this handoff.")
    key = studio_file_identity.signing_key(studio.studio_root() / "identity-signing")
    if studio_file_identity.key_fingerprint(key) == delivery["sender_sha256"]:
        raise ValueError("Use the independent receiving Studio signing identity to return a review.")
    events = [{"clip_id": identity, "audio_sha256": clips[identity]["audio_sha256"], "decision": decisions[identity]}
              for identity in sorted(decisions)]
    claim = {"delivery": delivery, "scope": SCOPE, "reviewer_identity": "self-declared",
             "events": events, "app": {"version": APP_VERSION, "build": APP_BUILD},
             "recorded_at": studio.now(), "time_basis": "local-system-clock"}
    return {"schema": SCHEMA, "claim": claim, "signature": studio_file_identity.sign(key, [SCHEMA, claim])}


def _read_response(path: Path) -> dict:
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 1 <= before.st_size <= RESPONSE_LIMIT:
            raise ValueError("Choose a regular Studio reviewer response within 256 KiB.")
        raw = stream.read(RESPONSE_LIMIT + 1)
        if len(raw) != before.st_size or studio_handoff._file_state(before) != studio_handoff._file_state(os.fstat(stream.fileno())):
            raise ValueError("The Studio reviewer response changed during the check.")
    return json.loads(raw, object_pairs_hook=studio_file_identity.unique_fields)


def verify_response(response: Path, receipt: Path, package: Path, sender: str, reviewer: str) -> dict:
    expected_reviewer = _fingerprint(reviewer)
    delivery, clips = _handoff(receipt, package, sender)
    record = _read_response(response)
    if (not isinstance(record, dict) or set(record) != {"schema", "claim", "signature"}
            or record["schema"] != SCHEMA or not isinstance(record["claim"], dict)):
        raise ValueError("Choose a signed Studio reviewer response.")
    claim = record["claim"]
    reviewer = studio_file_identity.verify(record["signature"], [SCHEMA, claim])
    if reviewer != expected_reviewer or reviewer == delivery["sender_sha256"]:
        raise ValueError("The response does not use the independently supplied receiving key.")
    if (claim.get("delivery") != delivery or claim.get("scope") != SCOPE
            or claim.get("reviewer_identity") != "self-declared"):
        raise ValueError("The response refers to a different delivery or review scope.")
    events = claim.get("events")
    if not isinstance(events, list) or not 1 <= len(events) <= len(clips):
        raise ValueError("The response has an invalid Dialogue review inventory.")
    seen = set()
    for event in events:
        identity = event.get("clip_id") if isinstance(event, dict) else None
        if (not isinstance(identity, str) or identity not in clips or identity in seen
                or set(event) != {"clip_id", "audio_sha256", "decision"}
                or event["audio_sha256"] != clips[identity]["audio_sha256"] or event["decision"] not in DECISIONS):
            raise ValueError("A returned review does not match an exact, unique Dialogue clip in the handoff.")
        seen.add(identity)
    return {"signature": "valid", "key_trust": "expected-sender-and-reviewer-matched",
            "scope": SCOPE, "reviewer_identity": "self-declared", "reviewed_clips": len(seen),
            "unreviewed_clips": len(clips) - len(seen), "events": events}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("list", "sign", "verify"):
        command = actions.add_parser(action)
        command.add_argument("receipt", type=Path)
        command.add_argument("package", type=Path)
        command.add_argument("--expect-sender", required=True)
        if action == "sign":
            command.add_argument("--reviewer", required=True)
            command.add_argument("--decision", metavar="CLIP_ID=DECISION", action="append", required=True)
        if action == "verify":
            command.add_argument("response", type=Path)
            command.add_argument("--expect-reviewer", required=True)
    options = parser.parse_args(arguments)
    try:
        if options.action == "list":
            delivery, clips = _handoff(options.receipt, options.package, options.expect_sender)
            result = {"scope": SCOPE, "delivery": delivery, "dialogue_clips": list(clips.values())}
        elif options.action == "sign":
            decisions = {}
            for entry in options.decision:
                identity, separator, outcome = entry.partition("=")
                if not separator or identity in decisions:
                    raise ValueError("Supply each clip once in CLIP_ID=DECISION form.")
                decisions[identity] = outcome
            result = make_response(options.receipt, options.package, options.expect_sender, options.reviewer, decisions)
        else:
            result = verify_response(options.response, options.receipt, options.package, options.expect_sender, options.expect_reviewer)
    except (OSError, ValueError, BadZipFile, RecursionError, RuntimeError) as error:
        parser.exit(1, f"Studio reviewer response failed: {error.strerror if isinstance(error, OSError) else error}\n")
    print(json.dumps(result, indent=2))
    return 0
