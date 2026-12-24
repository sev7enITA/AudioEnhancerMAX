"""Generate and audition a scene's translated dialogue against a fixed Studio revision."""
from collections import defaultdict
from contextlib import ExitStack
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from time import time
from typing import Annotated, Literal
from uuid import uuid4

import numpy as np
from pydantic import Field

from app.models.studio_dialogue import ClipId, DialogueSource, DubbingEvidence, TurnDraft
from app.services import dialogue, ipa_voice, project_studio as studio, studio_dialogue, studio_effects, studio_voice_checks, tts
from app.services.artifact_store import atomic_json, sha256_file

MAX_TURNS = 24
TRANSLATION_ENGINE = "apple-translation-installed"
TRANSLATION_HELPER = "AudioEnhancerMAX-SceneTranslation"
DIRECTION = re.compile(r"(\[[^\[\]\r\n]+\])")
TargetLanguage = Annotated[str, Field(pattern=r"^[a-z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,2}$", max_length=24)]


class DubTurn(TurnDraft):
    clip_id: ClipId


class DubbingDraft(studio.StudioModel):
    language: TargetLanguage
    turns: list[DubTurn] = Field(min_length=1, max_length=MAX_TURNS)
    suggestion_id: studio.IDENTITY | None = None
    quality_check: bool = False
    bounded_tempo: bool = False
    background_track_id: ClipId | None = None
    source_mode: Literal["dialogue", "captions"] = "dialogue"


class TranslateScene(studio.StudioModel):
    revision: int = Field(ge=1)
    scene_start: studio.SECONDS
    language: TargetLanguage
    source_mode: Literal["dialogue", "captions"] = "dialogue"


class ApplyDubbing(studio.StudioModel):
    revision: int = Field(ge=1)
    preview_id: studio.IDENTITY


def base_language(value: str) -> str:
    return value.lower().split("-")[0]


def language_of(asset: dict) -> str:
    return asset["dialogue"]["take"]["voice"]["language"]


def text_hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def bounds(clip: dict) -> tuple[int, int]:
    return round(clip["start"] * studio.RATE), round(studio.clip_end(clip) * studio.RATE)


def scene_slots(project: dict, scene_start: float) -> tuple:
    scene, window = studio_effects.comparison_window(project, scene_start)
    assets = {asset["id"]: asset for asset in project["assets"] if asset.get("dialogue")}
    muted = {track["id"] for track in project["tracks"] if track["muted"]}
    slots = []
    for clip in sorted(project["clips"], key=lambda item: (item["start"], item["id"])):
        if clip["asset_id"] not in assets or clip["track_id"] in muted:
            continue
        first, last = bounds(clip)
        if first >= window[1] or last <= window[0]:
            continue
        if first < window[0] or last > window[1]:
            raise ValueError("A dialogue clip crosses the scene boundary. Split it at the marker before dubbing.")
        slots.append((clip, assets[clip["asset_id"]]))
    if not slots or len(slots) > MAX_TURNS:
        raise ValueError(f"Select a scene with 1 to {MAX_TURNS} audible Dialogue clips.")
    return scene, window, slots


def scene_plan(project_id: str, revision: int, scene_start: float) -> dict:
    project = studio_dialogue.current_project(project_id, revision)
    scene, _, slots = scene_slots(project, scene_start)
    return {
        "scene": scene, "revision": revision,
        "translation_available": translation_supported(),
        "voices": list(selected_voices().values()),
        "turns": [
            {"clip_id": clip["id"], "start": clip["start"], "duration": (bounds(clip)[1] - bounds(clip)[0]) / studio.RATE,
             "text": asset["dialogue"]["draft"]["turn"]["text"], "language": language_of(asset),
             "voice_id": asset["dialogue"]["take"]["voice"]["voice_id"],
             "voice_name": asset["dialogue"]["take"]["voice"]["voice_name"]}
            for clip, asset in slots
        ],
    }


@lru_cache(maxsize=1)
def translation_supported() -> bool:
    version = platform.mac_ver()[0].split(".")[0]
    helper = ipa_voice.offline_helper(TRANSLATION_HELPER)
    if not helper or not version.isdigit() or int(version) < 26:
        return False
    try:
        subprocess.run([*ipa_voice._SANDBOX, str(helper), "--available"], timeout=5, capture_output=True, check=True)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def translate_lines(source: str, target: str, lines: list[str]) -> list[str]:
    helper = ipa_voice.offline_helper(TRANSLATION_HELPER)
    if not helper or not translation_supported():
        raise ValueError("On-device translation requires macOS 26 or later. You can enter the translated lines here.")
    with tempfile.TemporaryDirectory(prefix="aemax-translate-") as directory:
        request = Path(directory) / "translation.json"
        request.write_text(json.dumps({"source": source, "target": target, "lines": lines},
                                      ensure_ascii=False), encoding="utf-8")
        try:
            result = subprocess.run([*ipa_voice._SANDBOX, str(helper), str(request)],
                                    timeout=45, capture_output=True, check=True)
            translated = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise ValueError(f"On-device translation is unavailable for {source} → {target}. "
                             "Use installed system languages or enter the translated lines.") from error
    if not isinstance(translated, list) or len(translated) != len(lines) or any(
        not isinstance(line, str) or not line.strip() or "[" in line or "]" in line for line in translated
    ):
        raise ValueError("The on-device translator returned an invalid script. Enter the translated lines.")
    return translated


def suggestion_path(project_id: str) -> Path:
    return studio.project_path(project_id) / "dubbing-suggestion.json"


def suggest(project_id: str, request: TranslateScene) -> dict:
    project = studio_dialogue.current_project(project_id, request.revision)
    _, window, slots = scene_slots(project, request.scene_start)
    target = base_language(request.language)
    parts = {}
    groups = defaultdict(list)
    for clip, asset in slots:
        original = asset["dialogue"]["draft"]["turn"]["text"]
        clip_id = clip["id"]
        parts[clip_id] = fragments = DIRECTION.split(original)
        source = base_language(language_of(asset))
        if source != target:
            for index in range(0, len(fragments), 2):
                if fragments[index].strip():
                    groups[source].append((clip_id, index, fragments[index].strip()))
    if not groups:
        raise ValueError("Choose a target language that differs from the dialogue in the scene.")
    for source, pending in groups.items():
        localized = translate_lines(source, target, [line for _, _, line in pending])
        for (clip_id, index, _), translated in zip(pending, localized, strict=True):
            parts[clip_id][index] = translated.strip()
    texts = {clip_id: " ".join(part.strip() for part in fragments if part.strip()) for clip_id, fragments in parts.items()}
    if max(map(len, texts.values())) > 2000:
        raise ValueError("A translated turn exceeds the editor limit. Enter a shorter localized line.")
    studio_dialogue.current_project(project_id, request.revision)
    identity = uuid4().hex
    atomic_json(suggestion_path(project_id), {
        "id": identity, "revision": request.revision, "window": list(window), "language": target,
        "engine_version": platform.mac_ver()[0],
        "hashes": {clip_id: text_hash(texts[clip_id]) for group in groups.values() for clip_id, _, _ in group},
    })
    return {"suggestion_id": identity, "lines": texts}


def script_evidence(project_id: str, revision: int, window: tuple, draft: DubbingDraft) -> dict:
    if draft.suggestion_id is None:
        return {}
    try:
        receipt = json.loads(suggestion_path(project_id).read_bytes())
    except (OSError, ValueError):
        receipt = {}
    if (receipt.get("id"), receipt.get("revision"), receipt.get("window"), receipt.get("language")) != (
        draft.suggestion_id, revision, list(window), base_language(draft.language)
    ):
        raise ValueError("The translation suggestion has expired or belongs to a different scene. Suggest the lines again.")
    return receipt


def preview_dir(project_id: str, identity: str) -> Path:
    return studio.project_path(project_id) / "dubbing-previews" / identity


def clean_previews(project_id: str):
    directory = studio.project_path(project_id) / "dubbing-previews"
    expiration = time() - 24 * 3600
    for path in directory.glob("*"):
        try:
            if path.is_dir() and path.stat().st_mtime < expiration:
                shutil.rmtree(path, ignore_errors=True)
        except FileNotFoundError:
            continue


def fit(clip: dict, frames: np.ndarray, index: int) -> tuple[np.ndarray, int, int]:
    offset = round(clip["in_point"] * dialogue.RATE)
    stop = round(clip["out_point"] * dialogue.RATE)
    space = stop - offset
    if len(frames) > space:
        raise ValueError(f"Turn {index} needs {len(frames) / dialogue.RATE:.2f} s and its slot is "
                         f"{space / dialogue.RATE:.2f} s. Shorten the localized line or choose another voice.")
    padding = space - len(frames)
    return np.pad(frames, (offset, padding)), offset, padding


def fit_speed(clip: dict, original: np.ndarray, *, allow_tempo: bool) -> tuple[np.ndarray, float | None]:
    if not allow_tempo:
        return original, None
    from app.services.expressive_voice import _tempo

    space = round(clip["out_point"] * dialogue.RATE) - round(clip["in_point"] * dialogue.RATE)
    ratio = len(original) / max(space, 1)
    if not 1 < ratio <= 1.15:
        return original, None
    factor = min(1.15, ratio + 0.008)
    adjusted = _tempo(original.astype(np.float32) / 32768, dialogue.RATE, factor)
    return dialogue._pcm(adjusted, dialogue.RATE), factor


def check_fitted_take(source: DialogueSource, pcm: np.ndarray):
    take = source.take
    proof = take.dubbing
    first = proof.source_offset_frames
    last = first + proof.spoken_frames
    suggested = proof.script_origin != "editor_supplied"
    if (
        proof.end_frame <= proof.start_frame or take.previous_source_sha256 != proof.source_sha256
        or proof.target_language != take.voice.language or len(pcm) != last + proof.padding_frames
        or abs(2 * (len(pcm) - first) - (proof.end_frame - proof.start_frame)) > 2
        or dialogue._pcm_sha256(pcm[first:last]) != (proof.fitted_pcm_sha256 or proof.spoken_pcm_sha256)
        or (proof.method == "bounded-tempo-pad-v1") != bool(proof.fitted_pcm_sha256 and proof.tempo_factor)
        or np.any(pcm[:first]) or np.any(pcm[last:])
        or suggested != bool(proof.suggested_text_sha256 and proof.translation_engine and proof.translation_engine_version)
        or (suggested and (proof.script_origin == "local_translation") !=
            (proof.suggested_text_sha256 == text_hash(source.draft.turn.text)))
    ):
        raise ValueError("The dubbed take does not match its saved timing or script evidence.")


def verify_portable_lineage(assets: list[dict]):
    originals = {(asset["sha256"], asset["dialogue"]["take"]["input_sha256"],
                  language_of(asset)) for asset in assets if asset.get("dialogue")}
    for asset in assets:
        proof = (asset.get("dialogue") or {}).get("take", {}).get("dubbing")
        if proof and (proof["source_sha256"], proof["source_input_sha256"], proof["source_language"]) not in originals:
            raise ValueError("The project package lacks a matching original for a dubbed take.")


def selected_voices() -> dict:
    from app.services.expressive_voice import available_voices

    return {voice["id"]: voice for voice in (*ipa_voice.available_voices(), *tts.get_available_voices(),
                                              *available_voices())}


def prepare_turn(directory, identity, revision, scene, clip, old, target, selected, receipt, index, version, build,
                 *, cache: Path | None = None, inspect: bool = False, allow_tempo: bool = False):
    turn = target.turn
    if (turn.voice_id not in selected or turn.voice_profile_id
            or turn.language.lower() != selected[turn.voice_id]["language"].lower()):
        raise ValueError(f"Turn {index}. Select an installed voice in the target language.")
    draft = TurnDraft(turn=turn, pronunciation=target.pronunciation, pronunciation_ipa=target.pronunciation_ipa)
    record, report, frames, reused = studio_voice_checks.verified_turn(
        cache or directory / "checkpoints", draft, version, build,
    )
    spoken, tempo = fit_speed(clip, frames, allow_tempo=allow_tempo)
    fitted, offset, padding = fit(clip, spoken, index)
    suggestion = receipt.get("hashes", {}).get(clip["id"])
    origin = "editor_supplied"
    if suggestion:
        origin = "local_translation" if suggestion == text_hash(turn.text) else "edited_local_translation"
    start, end = bounds(clip)
    evidence = DubbingEvidence(
        comparison_id=identity, project_revision=revision, scene=scene, source_clip_id=clip["id"],
        source_sha256=old["sha256"], source_input_sha256=old["dialogue"]["take"]["input_sha256"],
        source_language=language_of(old), target_language=record["voice"]["language"],
        script_origin=origin, suggested_text_sha256=suggestion,
        translation_engine=TRANSLATION_ENGINE if suggestion else None,
        translation_engine_version=receipt.get("engine_version") if suggestion else None,
        start_frame=start, end_frame=end, source_offset_frames=offset, padding_frames=padding,
        spoken_frames=len(spoken), spoken_pcm_sha256=record["pcm_sha256"],
        method="bounded-tempo-pad-v1" if tempo else "natural-rate-pad-v1",
        fitted_pcm_sha256=dialogue._pcm_sha256(spoken) if tempo else None, tempo_factor=tempo,
    )
    staged = studio_dialogue.stage_turn(
        directory, draft, record, report, fitted, f"Dubbed turn {index} · {turn.language}.wav",
        previous=old["sha256"], dubbing=evidence,
    )
    quality = studio_voice_checks.inspect_take(spoken, draft) if inspect else None
    return (*staged, {"clip_id": clip["id"], "reused": reused, "quality": quality,
                      "spoken_seconds": len(spoken) / dialogue.RATE, "tempo_factor": tempo,
                      "available_seconds": (len(fitted) - offset) / dialogue.RATE})


def replace_sources(project: dict, replacements: dict) -> dict:
    return {**project, "clips": [
        {**clip, "asset_id": replacements[clip["id"]]["id"], "dialogue_review": None}
        if clip["id"] in replacements else clip for clip in project["clips"]
    ]}


def compare(project: dict, scene_start: float, draft: DubbingDraft, identity: str, directory: Path,
            progress, version: str, build: str) -> dict:
    scene, window, slots = scene_slots(project, scene_start)
    target = base_language(draft.language)
    turns = {turn.clip_id: turn for turn in draft.turns}
    if set(turns) != {clip["id"] for clip, _ in slots} or len(turns) != len(draft.turns):
        raise ValueError("Provide one localized turn for each audible Dialogue clip in the scene.")
    if any(base_language(turn.turn.language) != target for turn in turns.values()):
        raise ValueError("Use voices in the selected target language for every turn.")
    if all(base_language(language_of(asset)) == target for _, asset in slots):
        raise ValueError("Choose a target language that differs from the dialogue in the scene.")
    if len(project["assets"]) + len(slots) > 256:
        raise ValueError("There is not enough room to preserve the original and dubbed takes.")
    receipt = script_evidence(project["id"], project["revision"], window, draft)
    clean_previews(project["id"])
    prepared = preview_dir(project["id"], identity)
    prepared.mkdir(parents=True, mode=0o700)
    files = {mode: directory / f"{identity}-{mode}.wav" for mode in ("original", "dubbed")}
    replacements, pcm_paths, checks = {}, {}, []
    cache = studio.project_path(project["id"]) / "dubbing-checkpoints"
    try:
        voices = selected_voices()
        for index, (clip, old) in enumerate(slots, 1):
            item, _, pcm, check = prepare_turn(
                prepared, identity, project["revision"], scene, clip, old, turns[clip["id"]], voices,
                receipt, index, version, build, cache=cache, inspect=draft.quality_check,
                allow_tempo=draft.bounded_tempo,
            )
            checks.append(check)
            replacements[clip["id"]] = item
            pcm_paths[item["id"]] = pcm
            progress(0.7 * index / len(slots))
        dubbed = replace_sources(project, replacements)
        dubbed["assets"] = [*project["assets"], *replacements.values()]
        outcomes = {
            "original": studio.render_audio(project, files["original"], "wav",
                                            lambda part: progress(0.7 + part * 0.15), window=window),
            "dubbed": studio.render_audio(dubbed, files["dubbed"], "wav", lambda part: progress(0.85 + part * 0.15),
                                          window=window, prepared_pcm=pcm_paths),
        }
        original_languages = sorted({language_of(asset) for _, asset in slots})
        included = {clip["id"] for clip, _ in slots}
        original_turns = [entry for entry in studio_dialogue.dialogue_evidence(project) if entry["clip_id"] in included]
        dubbed_turns = [entry for entry in studio_dialogue.dialogue_evidence(dubbed) if entry["clip_id"] in included]
        muted = {track["id"] for track in project["tracks"] if track["muted"]}
        sources = {asset["id"]: asset for asset in project["assets"]}
        shared_clips = [
            {"clip": clip, "source_sha256": sources[clip["asset_id"]]["sha256"],
             "studio_pcm_sha256": sources[clip["asset_id"]]["pcm_sha256"]}
            for clip in project["clips"] if clip["id"] not in included and clip["track_id"] not in muted
            and bounds(clip)[0] < window[1] and bounds(clip)[1] > window[0]
        ]
        report = {
            "schema": "aemax.studio.dubbing.v1", "project_id": project["id"], "revision": project["revision"],
            "preview_id": identity, "scene": scene, "sample_rate": studio.RATE,
            "take_sample_rate": dialogue.RATE, "start_frame": window[0], "end_frame": window[1],
            "original_languages": original_languages, "target_language": target,
            "variants": outcomes, "original_turns": original_turns, "dubbed_turns": dubbed_turns,
            "shared_clips": shared_clips, "effects": studio_effects.effect_evidence(project, window),
            "turn_checks": [{**check, "quality": {key: value for key, value in check["quality"].items()
                                                  if key != "recognized_text"} if check["quality"] else None}
                            for check in checks],
        }
        atomic_json(directory / f"{identity}.json", report)
        atomic_json(prepared / "takes.json", replacements)
    except Exception:
        shutil.rmtree(prepared, ignore_errors=True)
        for file in (*files.values(), directory / f"{identity}.json"):
            file.unlink(missing_ok=True)
        raise
    return {"extension": "wav", "preview_id": identity, "scene": scene, "target_language": target,
            "original_languages": original_languages, "variants": outcomes, "turn_checks": checks,
            "clipped": any(item["clipped"] for item in outcomes.values())}


def apply(project_id: str, request: ApplyDubbing) -> dict:
    project = studio_dialogue.current_project(project_id, request.revision)
    directory = studio.project_path(project_id) / "output"
    prepared = preview_dir(project_id, request.preview_id)
    try:
        report = json.loads((directory / f"{request.preview_id}.json").read_bytes())
        sources = json.loads((prepared / "takes.json").read_bytes())
    except (OSError, ValueError) as error:
        raise ValueError("Render a fresh dubbing comparison before applying it.") from error
    if (report.get("schema"), report.get("project_id"), report.get("revision")) != (
        "aemax.studio.dubbing.v1", project_id, request.revision
    ):
        raise ValueError("This dubbing preview belongs to a different Studio revision.")
    for mode in ("original", "dubbed"):
        path = directory / f"{request.preview_id}-{mode}.wav"
        if not path.is_file() or sha256_file(path) != report["variants"][mode]["sha256"]:
            raise ValueError("The comparison audio has changed. Render and audition the scene again.")
    _, _, slots = scene_slots(project, report["scene"]["start"])
    auditioned = {item["clip_id"]: item for item in report["dubbed_turns"]}
    if set(sources) != {clip["id"] for clip, _ in slots} or set(sources) != set(auditioned):
        raise ValueError("The preview differs from the dialogue in the current scene.")
    assets = {asset["id"]: asset for asset in project["assets"]}
    for shared in report["shared_clips"]:
        studio.checked_pcm(project_id, assets[shared["clip"]["asset_id"]])
    with ExitStack() as stack:
        staging = studio_dialogue.media_staging(stack, project_id)
        staged = []
        for clip, old in slots:
            item = sources[clip["id"]]
            verified = auditioned[clip["id"]]
            source, pcm = studio.media_paths(project_id, item)
            original_copy = staging / source.name
            pcm_copy = staging / pcm.name
            shutil.copyfile(prepared / source.name, original_copy)
            shutil.copyfile(prepared / pcm.name, pcm_copy)
            take = DialogueSource.model_validate(item["dialogue"])
            proof = take.take.dubbing
            if (proof is None or proof.comparison_id != request.preview_id or proof.source_sha256 != old["sha256"]
                    or bounds(clip) != (proof.start_frame, proof.end_frame)
                    or take.take.model_dump() != verified["take"] or item["sha256"] != verified["source_sha256"]
                    or item["pcm_sha256"] != verified["studio_pcm_sha256"]
                    or sha256_file(original_copy) != item["sha256"] or sha256_file(pcm_copy) != item["pcm_sha256"]):
                raise ValueError("A dubbed source differs from the scene preview.")
            studio.checked_pcm(project_id, old)
            studio_dialogue.check_packaged_source(original_copy, take)
            staged.append((item, original_copy, pcm_copy))
        document = studio_dialogue.document_for(replace_sources(project, sources))
        revised = studio.save_project(project_id, request.revision, document, "Applied scene dubbing",
                                      prepared_media=tuple(staged))
    shutil.rmtree(prepared, ignore_errors=True)
    return revised
