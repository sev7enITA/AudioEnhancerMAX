"""Insert verified dialogue stems and apply a locally auditioned take to one Studio clip."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
from uuid import uuid4

import soundfile as sf

from app.config import APP_STORE_MODE
from app.models.schemas import DialogueRequest
from app.models.studio_dialogue import ApplyTurn, DialogueImport, DialogueSource, PreviewTurn, TurnDraft
from app.services import dialogue_governance, dialogue, dialogue_pronunciation, ipa_voice, project_studio as studio, studio_continuity
from app.services.artifact_store import atomic_json, sha256_file


def document_for(project: dict) -> studio.StudioDocument:
    return studio.StudioDocument.model_validate({key: project[key] for key in studio.StudioDocument.model_fields})


def current_project(project_id: str, revision: int) -> dict:
    project = studio.get_project(project_id)
    if project["revision"] != revision:
        raise studio.StaleStudioProject("Studio changed since this action started. Reload or preview the current revision.")
    return project


def source_for(project: dict, clip_id: str) -> tuple[dict, dict]:
    clip = next((clip for clip in project["clips"] if clip["id"] == clip_id), None)
    if clip is None:
        raise FileNotFoundError("The clip is absent from this Studio revision.")
    asset = next(item for item in project["assets"] if item["id"] == clip["asset_id"])
    if not asset.get("dialogue"):
        raise ValueError("Select a dialogue clip.")
    return clip, asset


def media_staging(stack: ExitStack, project_id: str) -> Path:
    media = studio.project_path(project_id) / "media"
    media.mkdir(parents=True, exist_ok=True)
    return Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".dialogue-", dir=media)))


def stage_turn(directory, draft, record, report, frames, name, previous=None, *, dubbing=None, caption_origin=None):
    identity = uuid4().hex
    original = directory / (identity + ".wav")
    pcm = directory / (identity + "-pcm.wav")
    sf.write(original, frames, dialogue.RATE, subtype="PCM_16")
    metadata = studio.prepare_audio(original, pcm)
    source = DialogueSource.model_validate({
        "draft": draft,
        "take": {
            "render_id": report["render_id"], "render_version": report["version"],
            "render_build": report["build"], "rendered_at": report["created_at"],
            "voice": record["voice"], "directions": record["directions"],
            "input_sha256": record["input_sha256"],
            "pcm_sha256": dialogue._pcm_sha256(frames) if dubbing else record["pcm_sha256"],
            "render_sha256": report["audio_sha256"], "previous_source_sha256": previous,
            "continuity": record.get("continuity"),
            "pronunciation": record.get("pronunciation"),
            "dubbing": dubbing, "caption_origin": caption_origin,
            "governance": dialogue_governance.clip_binding(report["render_id"], record),
            "dialogue_decision": dialogue_governance.source_decision(report["render_id"], record),
        },
    })
    item = {
        "id": identity, "name": name, "suffix": ".wav", **metadata,
        "sha256": sha256_file(original), "pcm_sha256": sha256_file(pcm),
        "dialogue": source.model_dump(),
    }
    return item, original, pcm


def check_packaged_source(original: Path, source: DialogueSource):
    draft, take = source.draft, source.take
    steps, tags = dialogue.draft_plan(draft.turn, draft.pronunciation, draft.pronunciation_ipa)
    expected_ipa = dialogue_pronunciation.evidence(steps)
    reported_ipa = take.pronunciation.model_dump() if take.pronunciation is not None else None
    with sf.SoundFile(original) as audio:
        if (
            audio.samplerate != dialogue.RATE or audio.channels != 1 or audio.subtype != "PCM_16"
            or len(audio) > dialogue.MAX_FRAMES
            or dialogue._steps_hash(draft.turn, steps) != take.input_sha256 or tags != take.directions
            or expected_ipa != reported_ipa
            or (expected_ipa and take.voice.engine != ipa_voice.ENGINE)
        ):
            raise ValueError("The package dialogue script or take does not match its evidence.")
        pcm = audio.read(dtype="int16")
    if dialogue._pcm_sha256(pcm) != take.pcm_sha256:
        raise ValueError("The package dialogue samples do not match the take.")
    if take.dubbing:
        from app.services.studio_dubbing import check_fitted_take
        check_fitted_take(source, pcm)
    declaration = draft.turn.voice_license.model_dump() if draft.turn.voice_license else None
    if take.governance:
        proof = take.governance.model_dump()
        record = {
            "turn": proof["turn"], "start_frame": proof["start_frame"], "end_frame": proof["end_frame"],
            "voice": take.voice.model_dump(), "input_sha256": take.input_sha256,
            "pcm_sha256": take.dubbing.spoken_pcm_sha256 if take.dubbing else take.pcm_sha256,
        }
        if declaration != proof["voice_license"] or proof != dialogue_governance.bind(
            take.render_id, record, proof["session_id"], proof["origin_render_id"], declaration,
        ):
            raise ValueError("The package dialogue license or provenance differs from the take.")
        if take.dialogue_decision:
            if take.dialogue_decision.binding_sha256 != proof["binding_sha256"]:
                raise ValueError("The packaged Dialogue decision refers to another take.")
            dialogue_governance.check_decision(take.render_id, proof["turn"], take.dialogue_decision)
    elif declaration is not None or take.dialogue_decision is not None:
        raise ValueError("The package dialogue has no evidence binding its declaration or decision.")


def add_dialogue(project_id: str, request: DialogueImport) -> dict:
    project = current_project(project_id, request.revision)
    document = document_for(project)
    if len(document.tracks) >= 32 or len(document.clips) + len(request.turns) > 256:
        raise ValueError("There is not enough room for this dialogue track and its clips.")
    if len(project["assets"]) + len(request.turns) > 256:
        raise ValueError("There is not enough room for the original dialogue takes.")
    track = studio.StudioTrack(id=uuid4().hex, name="Dialogue")
    document.tracks.append(track)
    start = round(max((studio.clip_end(clip) for clip in project["clips"]), default=0) * studio.RATE) / studio.RATE
    with ExitStack() as stack:
        directory = media_staging(stack, project_id)
        staged = []
        rendered = dialogue.verified_render_turns(
            stack, request.render_id, request.turns, request.pronunciation, request.pronunciation_ipa,
        )
        for turn, (record, report, frames) in zip(request.turns, rendered, strict=True):
            voice_name = record["voice"].get("voice_name") or record["voice"]["voice_id"]
            name = f"Turn {record['turn']} · {voice_name}"[:150] + ".wav"
            draft = TurnDraft(turn=turn, pronunciation=request.pronunciation, pronunciation_ipa=request.pronunciation_ipa)
            item = stage_turn(directory, draft, record, report, frames, name)
            staged.append(item)
            asset = item[0]
            document.clips.append(studio.StudioClip(
                id=uuid4().hex, asset_id=asset["id"], track_id=track.id, start=start, out_point=asset["duration"],
            ))
            start += asset["duration"] + dialogue.BETWEEN_TURNS_MS / 1000
        return studio.save_project(project_id, request.revision, document, "Added dialogue turns",
                                   prepared_media=tuple(staged))


def preview_path(project_id: str, clip_id: str) -> Path:
    return studio.project_path(project_id) / "dialogue-previews" / (clip_id + ".json")


def preview_turn(project_id: str, clip_id: str, request: PreviewTurn, version: str, build: str, *, stream=None) -> dict:
    project = current_project(project_id, request.revision)
    clip, asset = source_for(project, clip_id)
    if APP_STORE_MODE and request.turn.voice_profile_id:
        raise ValueError("Choose an installed voice available in this build.")
    draft = TurnDraft(turn=request.turn, pronunciation=request.pronunciation, pronunciation_ipa=request.pronunciation_ipa)
    render_request = DialogueRequest(
        turns=[draft.turn], pronunciation=draft.pronunciation, pronunciation_ipa=draft.pronunciation_ipa,
    )
    if request.continuity:
        rendered, continuity = studio_continuity.preview(
            project, clip, draft, request.continuity, render_request, version, build, stream=stream,
        )
    else:
        rendered = dialogue.render_dialogue(render_request, version=version, build=build, preview=stream)
        continuity = None
    current_project(project_id, request.revision)
    if stream:
        stream.check()
    path = preview_path(project_id, clip_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {
        "preview": rendered["render_id"], "revision": request.revision, "source_sha256": asset["sha256"],
        "draft": draft.model_dump(), "continuity": continuity,
    })
    return {**rendered, "continuity": continuity}


def planned_replacement(project: dict, clip: dict, old: dict, new: dict) -> dict:
    updated = {**clip, "asset_id": new["id"], "dialogue_review": None}
    full_take = clip["in_point"] == 0 and abs(clip["out_point"] - old["duration"]) < 1 / studio.RATE
    if full_take:
        updated["out_point"] = new["duration"]
    elif clip["out_point"] > new["duration"]:
        raise ValueError("This take is shorter than the source trim. Adjust the clip trim or preview a longer line.")
    length = updated["out_point"] - updated["in_point"]
    if max(updated["fade_in"], updated["fade_out"], *(point["time"] for point in updated["automation"])) > length:
        raise ValueError("This take is shorter than a fade or gain keyframe. Adjust those edits before replacing it.")
    old_end, new_end = studio.clip_end(clip), studio.clip_end(updated)
    if new_end > old_end + 1 / studio.RATE and any(
        item["id"] != clip["id"] and item["track_id"] == clip["track_id"]
        and new_end > item["start"] + 1 / studio.RATE and studio.clip_end(item) > old_end
        for item in project["clips"]
    ):
        raise ValueError("This take would extend into another clip. Move the clips apart or shorten the line.")
    return updated


def apply_turn(project_id: str, clip_id: str, request: ApplyTurn) -> dict:
    project = current_project(project_id, request.revision)
    clip, old = source_for(project, clip_id)
    try:
        claim = json.loads(preview_path(project_id, clip_id).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Preview the new take before replacing this clip.") from exc
    if (claim.get("preview") != request.render_id or claim.get("revision") != request.revision
            or claim.get("source_sha256") != old["sha256"]):
        raise ValueError("The preview belongs to a different take or Studio revision. Preview the current clip again.")
    if len(project["assets"]) >= 256:
        raise ValueError("There is not enough room to preserve the original and new take.")
    draft = TurnDraft.model_validate(claim["draft"])
    with ExitStack() as stack:
        directory = media_staging(stack, project_id)
        record, report, frames = next(dialogue.verified_render_turns(
            stack, request.render_id, [draft.turn], draft.pronunciation, draft.pronunciation_ipa,
        ))
        if record.get("continuity") != claim.get("continuity"):
            raise ValueError("The continuity report has changed. Preview the take again.")
        new = stage_turn(directory, draft, record, report, frames, old["name"], previous=old["sha256"])
        updated = planned_replacement(project, clip, old, new[0])
        document = document_for({**project, "clips": [updated if item["id"] == clip_id else item
                                                      for item in project["clips"]]})
        return studio.save_project(project_id, request.revision, document, "Replaced one dialogue take",
                                   prepared_media=(new,))


def review_turn(project_id: str, clip_id: str, revision: int, decision="approved") -> dict:
    project = current_project(project_id, revision)
    _, asset = source_for(project, clip_id)
    studio.checked_pcm(project_id, asset)
    return studio.save_project(project_id, revision, document_for(project), f"{decision.title()} dialogue clip",
                               review_clip=clip_id, dialogue_decision=decision)


def governance_report(project: dict) -> dict:
    """Summarize generated dialogue without script, prompt, or microphone audio."""
    decision_history = studio.dialogue_decisions(project["id"], project["revision"])
    result = []
    for entry in dialogue_evidence(project):
        take = entry["take"]
        proof = take.get("governance")
        binding = proof.get("binding_sha256") if proof else None
        result.append({
            **{name: entry[name] for name in ("clip_id", "source_sha256", "studio_pcm_sha256", "included_in_mix")},
            "role": "speech-synthesis", "source_origin": take["origin"],
            "render_id": take["render_id"], "render_sha256": take["render_sha256"],
            "session_id": proof["session_id"] if proof else None,
            "render_binding_sha256": binding,
            "model": dialogue_governance.model_evidence(take["voice"]),
            "voice": {key: take["voice"].get(key) for key in ("voice_id", "voice_name", "voice_profile_id", "language")},
            "voice_license": dialogue_governance.voice_license(proof["voice_license"] if proof else None),
            "upstream_dialogue_decision": take.get("dialogue_decision"),
            "studio_decision": entry["review"],
            "studio_decision_history": decision_history.get(entry["clip_id"], []),
            **({"dubbing": take["dubbing"]} if take.get("dubbing") else {}),
        })
    return {
        "schema": "audioenhancermax.studio-ai-governance/v1",
        "project_id": project["id"], "revision": project["revision"], "execution": "local",
        "session_ids": sorted({row["session_id"] for row in result if row["session_id"]}),
        "clips": result,
    }


def dialogue_evidence(project: dict) -> list[dict]:
    assets = {asset["id"]: asset for asset in project["assets"] if asset.get("dialogue")}
    muted = {track["id"] for track in project["tracks"] if track["muted"]}
    return [
        {"clip_id": clip["id"], "source_sha256": assets[clip["asset_id"]]["sha256"],
         "studio_pcm_sha256": assets[clip["asset_id"]]["pcm_sha256"],
         "included_in_mix": clip["track_id"] not in muted,
         "timeline_scene": studio_continuity.scene_at(project["markers"], clip["start"]).model_dump(),
         "take": assets[clip["asset_id"]]["dialogue"]["take"], "review": clip["dialogue_review"]}
        for clip in project["clips"] if clip["asset_id"] in assets
    ]
