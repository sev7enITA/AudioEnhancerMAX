"""Build an explicit, verified Qwen3 speech context from existing synthetic takes."""
from functools import partial
from pathlib import Path
import hashlib
import tempfile

import numpy as np
import soundfile as sf

from app.models.studio_dialogue import ContinuityEvidence, ContinuityReference, SceneContext, TurnDraft
from app.services import dialogue, expressive_voice
from app.services.tts import LocalSpeechUnavailable

SCENE_PREFIX = "Scene · "
MIN_REFERENCE_FRAMES = round(2.5 * dialogue.RATE)
MAX_REFERENCE_FRAMES = 15 * dialogue.RATE
CONTEXT_GAP_MS = 140
METHOD = "qwen3-icl-v1"


def scene_at(markers: list[dict], position: float) -> SceneContext:
    scenes = [item for item in markers if item["label"].startswith(SCENE_PREFIX) and item["time"] <= position]
    marker = max(scenes, key=lambda item: item["time"], default=None)
    return (SceneContext(label=marker["label"].removeprefix(SCENE_PREFIX), start=marker["time"])
            if marker else SceneContext(label="Opening scene", start=0))


def script_plan(draft: TurnDraft) -> tuple[list, str, str]:
    steps, _ = dialogue.draft_plan(draft.turn, draft.pronunciation, draft.pronunciation_ipa)
    if any(isinstance(value, dict) for _, value in steps):
        raise ValueError("This voice-continuity mode accepts text and spoken aliases. Choose an IPA voice for phonetic rules.")
    spoken = [(style, text) for style, text in steps if isinstance(text, str)]
    styles = {style for style, _ in spoken}
    if len(styles) != 1:
        raise ValueError("Continuity requires one delivery style per turn. Use a separate clip for a change of style.")
    return steps, spoken[0][0], " ".join(text for _, text in spoken)


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_prompt_source(project_id: str, asset: dict) -> tuple[np.ndarray, str, str]:
    from app.services.project_studio import media_paths

    original, _ = media_paths(project_id, asset)
    source = asset["dialogue"]
    draft = TurnDraft.model_validate(source["draft"])
    steps, style, text = script_plan(draft)
    try:
        with original.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != asset["sha256"]:
                raise ValueError("The continuity source WAV has changed.")
            stream.seek(0)
            with sf.SoundFile(stream) as audio:
                if (
                    audio.samplerate != dialogue.RATE or audio.channels != 1 or audio.subtype != "PCM_16"
                    or not MIN_REFERENCE_FRAMES <= len(audio) <= MAX_REFERENCE_FRAMES
                ):
                    raise ValueError("The continuity reference must contain 2.5 to 15 seconds of speech.")
                pcm = audio.read(dtype="int16")
    except (OSError, RuntimeError) as exc:
        raise ValueError("The continuity source is unavailable. Relink the exact WAV.") from exc
    if (dialogue._pcm_sha256(pcm) != source["take"]["pcm_sha256"]
            or dialogue._steps_hash(draft.turn, steps) != source["take"]["input_sha256"]):
        raise ValueError("The continuity waveform or script differs from the original evidence.")
    return pcm, text, style


def eligible(asset: dict, draft: TurnDraft) -> bool:
    data = asset.get("dialogue")
    if not data or data["take"]["origin"] != "local_render" or not asset["available"]:
        return False
    turn = data["draft"]["turn"]
    return (
        turn["voice_id"] == draft.turn.voice_id
        and turn["language"] == draft.turn.language
        and not turn.get("voice_profile_id")
        and MIN_REFERENCE_FRAMES <= round(asset["duration"] * dialogue.RATE) <= MAX_REFERENCE_FRAMES
    )


def describe_reference(project: dict, clip: dict, asset: dict, text: str) -> ContinuityReference:
    review = clip.get("dialogue_review") or {}
    return ContinuityReference(
        clip_id=clip["id"], source_sha256=asset["sha256"],
        pcm_sha256=asset["dialogue"]["take"]["pcm_sha256"], spoken_sha256=text_digest(text),
        scene=scene_at(project["markers"], clip["start"]),
        reviewed_revision=review.get("revision") if review.get("decision", "approved") == "approved" else None,
    )


def build_prompt(project: dict, target: dict, draft: TurnDraft, choice) -> tuple:
    if draft.turn.voice_profile_id or not expressive_voice.continuity_voice(draft.turn.voice_id):
        raise ValueError("Continuity uses local synthetic Qwen3 VoiceDesign takes in Italian or English.")
    if not expressive_voice.continuity_available():
        raise LocalSpeechUnavailable("Install the local Qwen3 Base checkpoint to use dialogue continuity.")
    steps, style, _ = script_plan(draft)
    assets = {asset["id"]: asset for asset in project["assets"]}
    earlier = [clip for clip in project["clips"] if clip["start"] < target["start"]]
    reference = next((clip for clip in earlier if clip["id"] == choice.reference_clip_id), None)
    if (reference is None or (reference.get("dialogue_review") or {}).get("decision") == "rejected"
            or not eligible(assets[reference["asset_id"]], draft)):
        raise ValueError("Choose an earlier, locally generated take of the same Qwen3 voice and language.")
    asset = assets[reference["asset_id"]]
    take = asset["dialogue"]["take"]
    if take["voice"]["engine"] != expressive_voice.ENGINE or take.get("continuity"):
        raise ValueError("Choose an original VoiceDesign take as the fixed voice reference.")

    pcm, spoken, reference_style = read_prompt_source(project["id"], asset)
    if reference_style != style:
        raise ValueError("Match the reference's delivery style, or choose another original take for this scene.")
    anchor = describe_reference(project, reference, asset, spoken)
    scene = scene_at(project["markers"], target["start"])
    preceding = None
    if choice.follow_scene:
        muted = {track["id"] for track in project["tracks"] if track["muted"]}
        for clip in sorted(earlier, key=lambda item: item["start"], reverse=True):
            candidate = assets[clip["asset_id"]]
            if (
                (clip.get("dialogue_review") or {}).get("decision") == "rejected"
                or not eligible(candidate, draft) or scene_at(project["markers"], clip["start"]) != scene
                or clip["track_id"] in muted or clip["in_point"] != 0
                or abs(clip["out_point"] - candidate["duration"]) > 1 / dialogue.RATE
                or clip["start"] + clip["out_point"] > target["start"] + 1 / dialogue.RATE
            ):
                continue
            context = candidate["dialogue"]["take"].get("continuity")
            if not context or context["reference"]["source_sha256"] != anchor.source_sha256 or context["style"] != style:
                continue
            other, other_text, _ = read_prompt_source(project["id"], candidate)
            gap = dialogue._silence(CONTEXT_GAP_MS)
            if len(pcm) + len(gap) + len(other) <= MAX_REFERENCE_FRAMES:
                pcm = np.concatenate((pcm, gap, other))
                spoken += " " + other_text
                preceding = describe_reference(project, clip, candidate, other_text)
            break

    seed = int(dialogue._steps_hash(draft.turn, steps)[:8], 16) & 0x7fffffff
    evidence = ContinuityEvidence(
        method=METHOD, project_revision=project["revision"], reference=anchor, prior_turn=preceding,
        scene=scene, follow_scene=choice.follow_scene, style=style, seed=seed,
        conditioning_pcm_sha256=dialogue._pcm_sha256(pcm), conditioning_text_sha256=text_digest(spoken),
    )
    return pcm, spoken, evidence


def anchored_turn(folder: Path, seed: int, turn, steps):
    passages = [value for _, value in steps if isinstance(value, str)]
    rendered, metadata = expressive_voice.context_passages(passages, turn.voice_id, folder, seed)
    chunks = iter(rendered)

    def passage(_text, **_settings):
        pcm, rate = next(chunks)
        return pcm, rate, metadata

    return dialogue._synthesize_turn(turn, steps, synthesize=passage)


def preview(project: dict, target: dict, draft: TurnDraft, choice, request, version: str, build: str, *, stream=None) -> tuple:
    pcm, spoken, evidence = build_prompt(project, target, draft, choice)
    with tempfile.TemporaryDirectory(prefix="aemax-continuity-") as directory:
        folder = Path(directory)
        sf.write(folder / "reference.wav", pcm, dialogue.RATE, subtype="PCM_16")
        (folder / "reference.txt").write_text(spoken, encoding="utf-8")
        rendered = dialogue.render_dialogue(
            request, version=version, build=build, render_turn=partial(anchored_turn, folder, evidence.seed),
            continuity=evidence.model_dump(), preview=stream,
        )
    return rendered, evidence.model_dump()


def verify_portable_lineage(project_id: str, assets: list[dict]):
    originals = {item["sha256"]: item for item in assets if item.get("dialogue")}
    verified = {}
    gap = dialogue._silence(CONTEXT_GAP_MS)
    for asset in assets:
        if not asset.get("dialogue"):
            continue
        stored = asset["dialogue"]["take"].get("continuity")
        if not stored:
            continue
        take = ContinuityEvidence.model_validate(stored)
        target = TurnDraft.model_validate(asset["dialogue"]["draft"])
        steps, style, _ = script_plan(target)
        if style != take.style or (int(dialogue._steps_hash(target.turn, steps)[:8], 16) & 0x7fffffff) != take.seed:
            raise ValueError("The portable continuity delivery differs from its evidence.")
        fragments = []
        transcripts = []
        for reference in (take.reference, take.prior_turn):
            if reference is None:
                continue
            ref = originals.get(reference.source_sha256)
            if ref is None:
                raise ValueError("The project package lacks a continuity source.")
            source_turn = ref["dialogue"]["draft"]["turn"]
            if (source_turn["voice_id"], source_turn["language"]) != (target.turn.voice_id, target.turn.language):
                raise ValueError("The project package changed the continuity reference voice.")
            if reference.source_sha256 not in verified:
                verified[reference.source_sha256] = read_prompt_source(project_id, ref)
            pcm, text, source_style = verified[reference.source_sha256]
            if (dialogue._pcm_sha256(pcm) != reference.pcm_sha256 or text_digest(text) != reference.spoken_sha256
                    or source_style != style):
                raise ValueError("A portable continuity reference differs from its evidence.")
            fragments.append(pcm)
            transcripts.append(text)
        context = fragments[0] if len(fragments) == 1 else np.concatenate((fragments[0], gap, fragments[1]))
        if (dialogue._pcm_sha256(context) != take.conditioning_pcm_sha256
                or text_digest(" ".join(transcripts)) != take.conditioning_text_sha256):
            raise ValueError("The portable voice context differs from its evidence.")
