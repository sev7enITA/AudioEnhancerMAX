"""Inventory voice-rights evidence for the media a Studio project ZIP carries."""
from __future__ import annotations

import hashlib

from app.release import APP_BUILD, APP_VERSION
from app.services import dialogue_governance, project_studio as studio, studio_file_identity

SCHEMA = "audioenhancermax.studio-reviewer-preflight/v1"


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
            "license_reference_sha256": hashlib.sha256(reference.encode("utf-8")).hexdigest() if reference else None,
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
