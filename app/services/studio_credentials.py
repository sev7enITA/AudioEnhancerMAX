"""Offline C2PA output for a saved Studio WAV render, with an explicit interval map."""
from __future__ import annotations

from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from app.services import content_credentials as credentials, project_studio as studio, studio_captions
from app.services.artifact_store import atomic_json, sha256_file

SIGNATURE_SCHEMA = "audioenhancermax.studio-credentials/v1"
PCM_DOMAIN = "studio-prepared-pcm-components"
CREATED_EMPTY = "http://c2pa.org/digitalsourcetype/empty"


def active_render_sources(project: dict) -> tuple[list[dict], list[dict]]:
    tracks = {track["id"] for track in project["tracks"] if not track["muted"]}
    clips = [clip for clip in project["clips"] if clip["track_id"] in tracks
             and round(studio.clip_end(clip) * studio.RATE) > round(clip["start"] * studio.RATE)]
    sources = {asset["id"]: asset for asset in project["assets"]}
    return clips, [sources[asset_id] for asset_id in dict.fromkeys(clip["asset_id"] for clip in clips)]


def _intervals(clips: list[dict], assets: list[dict]) -> list[dict]:
    generated = {}
    for asset in assets:
        if asset.get("dialogue"):
            generated[asset["id"]] = "speech-synthesis", asset["dialogue"]["take"].get("origin")
        elif asset.get("sound_effect"):
            generated[asset["id"]] = "generated-sound-effect", asset["sound_effect"].get("origin")
    return [
        {
            "first_frame": round(clip["start"] * studio.RATE),
            "end_frame_exclusive": round(studio.clip_end(clip) * studio.RATE),
            "role": generated[clip["asset_id"]][0],
            "evidence_origin": ("imported-declaration" if generated[clip["asset_id"]][1] == "project_package"
                                else "local-studio-receipt"),
        }
        for clip in sorted(clips, key=lambda clip: (clip["start"], clip["id"]))
        if clip["asset_id"] in generated
    ]


def snapshot_render(source: Path, destination: Path, expected_digest: str) -> None:
    digest = sha256()
    with source.open("rb") as reader, destination.open("wb") as writer:
        for chunk in iter(lambda: reader.read(1024 * 1024), b""):
            digest.update(chunk)
            writer.write(chunk)
    if digest.hexdigest() != expected_digest:
        raise credentials.CredentialsError("The unsigned WAV no longer matches the saved render.")


def _verify_pcm(original: Path, signed: Path) -> None:
    with sf.SoundFile(original) as before, sf.SoundFile(signed) as after:
        geometry = lambda stream: (len(stream), stream.channels, stream.samplerate, stream.subtype)
        if geometry(before) != geometry(after):
            raise credentials.CredentialsError("The signed copy changed the rendered audio format.")
        while True:
            source = before.read(studio.BLOCK, dtype="int32")
            output = after.read(studio.BLOCK, dtype="int32")
            if not np.array_equal(source, output):
                raise credentials.CredentialsError("The signed copy changed the rendered PCM.")
            if not len(source):
                break


def _add_components(builder, project_id: str, ingredients: list[tuple[str, dict]]) -> None:
    for label, asset in ingredients:
        pcm = studio.checked_pcm(project_id, asset)
        expected = asset.get("pcm_sha256")
        if not expected:
            raise credentials.CredentialsError("Prepare this source again to check its PCM fingerprint.")
        with pcm.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise credentials.CredentialsError("A prepared Studio component changed during signing.")
            stream.seek(0)
            builder.add_ingredient({"title":"Prepared Studio audio", "relationship":"componentOf", "label":label},
                                   "audio/wav", stream)
            stream.seek(0)
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise credentials.CredentialsError("A prepared Studio component changed during signing.")


def sign(project: dict, parent_job: dict, root: Path, identity: str, app_version: str) -> dict:
    parent = parent_job["id"]
    source = root / f"{parent}.wav"
    report = root / f"{parent}.json"
    expected = parent_job["result"]["sha256"]
    report_digest = parent_job["result"]["report_sha256"]
    if sha256_file(report) != report_digest:
        raise credentials.CredentialsError("The processing report no longer matches the saved render.")
    clips, assets = active_render_sources(project)
    if not assets:
        raise credentials.CredentialsError("Render a Studio mix with at least one audible source.")
    ingredients = [(f"studio-component-{index}", asset) for index, asset in enumerate(assets, 1)]
    cues, *_ = studio.caption_export(project, "vtt")
    evidence = {
        "schema_version": 1,
        "revision": project["revision"],
        "sample_rate_hz": studio.RATE,
        "unsigned_render_sha256": expected,
        "processing_report_sha256": report_digest,
        "component_basis": PCM_DOMAIN,
        "generated_intervals": _intervals(clips, assets),
    }
    if cues:
        payload = studio_captions.format_subtitles(cues, "vtt").encode("utf-8")
        evidence["captions"] = {"format":"vtt", "sha256":sha256(payload).hexdigest()}
    manifest = {
        "claim_generator_info": [{"name": "AudioEnhancerMAX", "version": app_version}],
        "title": "AudioEnhancerMAX Studio mix",
        "assertions": [
            {
                "label": "c2pa.actions.v2",
                "data": {"actions": [
                    {"action":"c2pa.created", "digitalSourceType":CREATED_EMPTY},
                    {"action":"c2pa.placed", "parameters":{"ingredientIds":[label for label, _ in ingredients]}},
                ], "allActionsIncluded": False},
            },
            {"label":credentials.STUDIO_ASSERTION_LABEL,"data":evidence},
        ],
    }
    c2pa = credentials._sdk()
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".studio-credentials-", dir=root) as temp:
        stage = Path(temp)
        unsigned, output = stage / "unsigned.wav", stage / "signed.wav"
        snapshot_render(source, unsigned, expected)
        try:
            signer, _ = credentials._signer(c2pa, offline=True)
            with (signer, credentials._validation_context(c2pa) as context,
                  c2pa.Builder.from_json(manifest, context=context) as builder,
                  unsigned.open("rb") as original, output.open("w+b") as signed):
                builder.set_intent(c2pa.C2paBuilderIntent.CREATE)
                _add_components(builder, project["id"], ingredients)
                builder.sign(signer, "audio/wav", original, signed)
                signed.seek(0)
                verification = credentials.inspect_stream(signed, ".wav")
        except (c2pa.C2paError, OSError) as exc:
            raise credentials.CredentialsError("Could not sign the Studio WAV with the local Content Credentials identity.") from exc
        if verification["status"] not in {"valid","trusted"} or not verification["embedded"]:
            raise credentials.CredentialsError("The signed Studio copy did not pass Content Credentials verification.")
        if verification.get("studio_intervals", {}).get("generated_intervals") != evidence["generated_intervals"]:
            raise credentials.CredentialsError("The generated-audio map could not be verified in the signed copy.")
        _verify_pcm(unsigned, output)
        digest = sha256_file(output)
        atomic_json(stage / "report.json", {
            "schema": SIGNATURE_SCHEMA,
            "output_sha256": digest,
            "assertion": evidence,
            "validation": verification,
            "pcm_comparison": "bit-exact",
        })
        unsigned.unlink()
        stage.rename(root / f"{identity}-credentials")
    return {"extension":"wav", "sha256":digest,"credential_status":verification["status"],
            "interval_count":len(evidence["generated_intervals"])}
