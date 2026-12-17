"""Generate and audition effects locally, then attach exact takes to Studio revisions."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import secrets
import shutil
import tempfile
from uuid import uuid4

import soundfile as sf

from app.models.studio_effects import EffectApply, EffectEvidence, EffectPreview
from app.services import project_studio as studio
from app.services import studio_effect_synthesis as synthesis
from app.services.artifact_store import atomic_json, sha256_file
from app.services.studio_continuity import SCENE_PREFIX, scene_at
from app.services.studio_dialogue import current_project, document_for


def preview_path(project_id: str, preview_id: str) -> Path:
    return studio.project_path(project_id) / "effect-previews" / preview_id


def preview_effect(project_id: str, request: EffectPreview, version: str, build: str) -> dict:
    project = current_project(project_id, request.revision)
    start = round(request.start * studio.RATE) / studio.RATE
    if start + request.recipe.duration > studio.MAX_SECONDS:
        raise ValueError("This effect would extend beyond the Studio timeline.")
    seed = request.seed if request.seed is not None else secrets.randbits(32)
    pcm = synthesis.generate(request.recipe, seed)
    identity = uuid4().hex
    target = preview_path(project_id, identity)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".effect-", dir=target.parent) as temp:
        directory = Path(temp)
        wave = directory / "preview.wav"
        sf.write(wave, pcm, synthesis.RATE, subtype="PCM_16")
        numpy_version, scipy_version = synthesis.runtime_versions()
        evidence = EffectEvidence(
            recipe=request.recipe, seed=seed, frames=len(pcm), numpy_version=numpy_version,
            scipy_version=scipy_version, recipe_sha256=synthesis.recipe_digest(request.recipe, seed),
            pcm_sha256=synthesis.pcm_digest(pcm), preview_sha256=sha256_file(wave),
            app_version=version, app_build=build, generated_at=studio.now(),
            project_id=project_id, project_revision=project["revision"],
            scene=scene_at(project["markers"], start), start=start,
        )
        atomic_json(directory / "evidence.json", evidence.model_dump())
        current_project(project_id, request.revision)
        directory.rename(target)
    return {
        "preview_id": identity, "audio_url": f"/api/studio/projects/{project_id}/effects/{identity}/preview",
        "effect": evidence.model_dump(), "duration": len(pcm) / synthesis.RATE,
    }


def verify_effect(path: Path, evidence: EffectEvidence, *, verify_recipe: bool = False):
    if (evidence.frames != round(evidence.recipe.duration * synthesis.RATE)
            or evidence.recipe_sha256 != synthesis.recipe_digest(evidence.recipe, evidence.seed)):
        raise ValueError("The sound effect recipe differs from its evidence.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != evidence.preview_sha256:
            raise ValueError("The generated effect WAV differs from its evidence.")
        stream.seek(0)
        with sf.SoundFile(stream) as wav:
            if (wav.samplerate != synthesis.RATE or wav.channels != 2 or wav.subtype != "PCM_16"
                    or len(wav) != evidence.frames
                    or synthesis.pcm_digest(wav.read(dtype="int16")) != evidence.pcm_sha256):
                raise ValueError("The generated effect samples differ from their evidence.")
    if verify_recipe and synthesis.runtime_versions() == (evidence.numpy_version, evidence.scipy_version):
        if synthesis.pcm_digest(synthesis.generate(evidence.recipe, evidence.seed)) != evidence.pcm_sha256:
            raise ValueError("The package's recipe does not reproduce the generated effect.")


def apply_effect(project_id: str, request: EffectApply) -> dict:
    project = current_project(project_id, request.revision)
    directory = preview_path(project_id, request.preview_id)
    try:
        evidence = EffectEvidence.model_validate_json((directory / "evidence.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError("Generate and listen to a preview before adding the effect.") from exc
    if evidence.project_id != project_id or evidence.project_revision != request.revision:
        raise studio.StaleStudioProject("Studio changed after this effect preview. Generate a new preview.")
    if not (directory / "preview.wav").is_file():
        raise ValueError("This effect preview is unavailable. Generate it again.")
    if len(project["clips"]) >= 256 or len(project["assets"]) >= 256:
        raise ValueError("There is no room for another generated clip in this project.")
    document = document_for(project)
    ambience = evidence.recipe.sound in synthesis.AMBIENCE
    track_name = "Effects · Ambience" if ambience else "Effects · Foley"
    track = next((item for item in document.tracks if item.name == track_name and not item.muted), None)
    if track is None:
        if len(document.tracks) >= 32:
            raise ValueError("Add room for an effects track before inserting this clip.")
        track = studio.StudioTrack(id=uuid4().hex, name=track_name)
        document.tracks.append(track)
    identity = uuid4().hex
    asset = {
        "id": identity, "name": f"{synthesis.NAMES[evidence.recipe.sound]}.wav",
        "suffix": ".wav", "sound_effect": evidence.model_dump(),
    }
    media = studio.project_path(project_id) / "media"
    media.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".effect-", dir=media) as temp:
        original, pcm = Path(temp) / "original.wav", Path(temp) / "pcm.wav"
        shutil.copyfile(directory / "preview.wav", original)
        verify_effect(original, evidence)
        asset.update(studio.prepare_audio(original, pcm),
                     sha256=evidence.preview_sha256, pcm_sha256=sha256_file(pcm))
        clip = studio.StudioClip(
            id=uuid4().hex, asset_id=identity, track_id=track.id, start=evidence.start,
            out_point=asset["duration"], gain_db=-17 if ambience else -10,
        )
        document.clips.append(clip)
        return studio.save_project(project_id, request.revision, document, "Added generated sound effect",
                                   prepared_media=((asset, original, pcm),))


def review_effect(project_id: str, clip_id: str, revision: int) -> dict:
    project = current_project(project_id, revision)
    clip = next((item for item in project["clips"] if item["id"] == clip_id), None)
    if not clip:
        raise FileNotFoundError("The effect clip is absent from this Studio revision.")
    asset = next(item for item in project["assets"] if item["id"] == clip["asset_id"])
    if not asset.get("sound_effect"):
        raise ValueError("Select a generated sound effect.")
    studio.checked_pcm(project_id, asset)
    return studio.save_project(project_id, revision, document_for(project), "Reviewed generated sound effect",
                               review_clip=clip_id)


def effect_evidence(project: dict, window: tuple[int, int] | None = None) -> list[dict]:
    assets = {asset["id"]: asset for asset in project["assets"] if asset.get("sound_effect")}
    muted = {track["id"] for track in project["tracks"] if track["muted"]}
    return [
        {"clip_id": clip["id"], "source_sha256": assets[clip["asset_id"]]["sha256"],
         "studio_pcm_sha256": assets[clip["asset_id"]]["pcm_sha256"], "included_in_mix": clip["track_id"] not in muted,
         "timeline_scene": scene_at(project["markers"], clip["start"]).model_dump(),
         "generation": assets[clip["asset_id"]]["sound_effect"], "review": clip["effect_review"]}
        for clip in project["clips"] if clip["asset_id"] in assets and (
            window is None or round(clip["start"] * studio.RATE) < window[1]
            and round(studio.clip_end(clip) * studio.RATE) > window[0]
        )
    ]


def comparison_window(project: dict, scene_start: float) -> tuple[dict, tuple[int, int]]:
    boundaries = {0, *(round(marker["time"] * studio.RATE) for marker in project["markers"]
                       if marker["label"].startswith(SCENE_PREFIX))}
    start = round(scene_start * studio.RATE)
    end = round(max((studio.clip_end(clip) for clip in project["clips"]), default=0) * studio.RATE)
    if start not in boundaries or start >= end:
        raise ValueError("Select a scene that contains audio.")
    stop = min({end, *(position for position in boundaries if position > start)})
    scene = scene_at(project["markers"], scene_start).model_dump()
    return scene, (start, stop)


def compare_effects(project: dict, scene_start: float, directory: Path, identity: str, progress) -> dict:
    scene, window = comparison_window(project, scene_start)
    effects = effect_evidence(project, window)
    if not any(item["included_in_mix"] for item in effects):
        raise ValueError("Add an audible generated effect to this scene before comparing it.")
    variants = {}
    files = {mode: directory / f"{identity}-{mode}.wav" for mode in ("without", "with")}
    try:
        for index, (mode, path) in enumerate(files.items()):
            variants[mode] = studio.render_audio(
                project, path, "wav", lambda fraction: progress((index + fraction) / 2),
                window=window, bypass_effects=mode == "without",
            )
        report = {
            "schema": "aemax.studio.effect-comparison.v1", "project_id": project["id"],
            "revision": project["revision"], "scene": scene, "sample_rate": studio.RATE,
            "start_frame": window[0], "end_frame": window[1],
            "comparison": "generated_effects_bypass", "variants": variants,
            "effects": effects, "document": {field: project[field] for field in studio.StudioDocument.model_fields},
            "source_sha256": {item["id"]: item["sha256"] for item in project["assets"]},
        }
        atomic_json(directory / f"{identity}.json", report)
    except Exception:
        for path in files.values():
            path.unlink(missing_ok=True)
        raise
    return {"extension": "wav", "scene": scene, "variants": variants,
            "clipped": any(item["clipped"] for item in variants.values())}
