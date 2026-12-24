"""Build a target-language Studio track from reviewed, revision-bound captions."""

from collections import defaultdict
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import shutil
from statistics import median
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.models.studio_dialogue import CaptionTakeOrigin, DialogueSource, TurnDraft
from app.services import dialogue, project_studio as studio, studio_dialogue, studio_dubbing, studio_effects
from app.services import studio_voice_checks
from app.services.artifact_store import atomic_json, sha256_file

SCHEMA = "aemax.studio.caption-dub.v1"


def caption_slots(project: dict, scene_start: float) -> tuple:
    scene, window = studio_effects.comparison_window(project, scene_start)
    assets = {asset["id"]: asset for asset in project["assets"]}
    selected, skipped = [], 0
    for cue in project["caption_timeline"]:
        start, end = round(cue["start"] * studio.RATE), round(cue["end"] * studio.RATE)
        if start >= window[1] or end <= window[0]:
            continue
        if not cue["reviewed"] or start < window[0] or end > window[1] or end - start < studio.RATE // 100:
            skipped += 1
            continue
        clips = cue.get("clip_ids", [])
        cue_fx = studio.studio_file_identity.canonical(cue)
        source = assets.get(cue["asset_id"])
        evidence = CaptionTakeOrigin(cue_id=cue["id"], source_clip_ids=clips,
                                     source_sha256=source["sha256"] if source else None,
                                     cue_sha256=sha256(cue_fx).hexdigest(), project_revision=project["revision"],
                                     start_frame=start, end_frame=end)
        identity = uuid5(NAMESPACE_URL, "aemax:caption-dub:" + evidence.cue_sha256).hex
        selected.append({"clip_id": identity, "evidence": evidence, "text": cue["text"],
                         "language": cue.get("language") or "und", "speaker": cue.get("speaker")})
    if not 1 <= len(selected) <= studio_dubbing.MAX_TURNS:
        raise ValueError(f"Review 1 to {studio_dubbing.MAX_TURNS} complete subtitle cues inside the scene.")
    return scene, window, selected, skipped


def plan(project_id: str, revision: int, scene_start: float) -> dict:
    project = studio_dialogue.current_project(project_id, revision)
    scene, _, slots, skipped = caption_slots(project, scene_start)
    raw = [(slot, slot["evidence"]) for slot in slots]
    rates = defaultdict(list)
    source_clips = {clip_id for _, evidence in raw for clip_id in evidence.source_clip_ids}
    source_tracks = {clip["track_id"] for clip in project["clips"] if clip["id"] in source_clips}
    for slot, evidence in raw:
        duration = (evidence.end_frame - evidence.start_frame) / studio.RATE
        slot["rate"] = len(slot["text"].split()) / duration
        if slot["speaker"] and duration >= 0.6:
            rates[slot["speaker"]].append(slot["rate"])
    for slot, _ in raw:
        same_speaker = rates.get(slot["speaker"], [])
        pace = slot["rate"] / max(median(same_speaker), 0.001) if len(same_speaker) >= 3 else 1
        slot["pacing"] = "energetic" if pace > 1.25 else "calm" if pace < 0.75 else None
    return {"background_tracks": [track for track in project["tracks"] if track["id"] not in source_tracks],
            "scene": scene, "revision": revision, "voices": list(studio_dubbing.selected_voices().values()),
            "translation_available": studio_dubbing.translation_supported(), "skipped_cues": skipped,
            "turns": [{"clip_id": slot["clip_id"], "text": slot["text"], "language": slot["language"],
                       "voice_id": None, "speaker": slot["speaker"], "start": evidence.start_frame / studio.RATE,
                       "pacing": slot["pacing"],
                       "duration": (evidence.end_frame - evidence.start_frame) / studio.RATE,
                       "overlap": any(other is not evidence and other.start_frame < evidence.end_frame
                                      and other.end_frame > evidence.start_frame for _, other in raw)}
                      for slot, evidence in raw]}


def translated(project_id: str, request: studio_dubbing.TranslateScene) -> dict:
    project = studio_dialogue.current_project(project_id, request.revision)
    _, _, slots, _ = caption_slots(project, request.scene_start)
    target = studio_dubbing.base_language(request.language)
    groups = defaultdict(list)
    for slot in slots:
        source = studio_dubbing.base_language(slot["language"])
        if source != "und":
            groups[source].append(slot)
    lines = {}
    for source, group in groups.items():
        originals = [slot["text"] for slot in group]
        results = originals if source == target else studio_dubbing.translate_lines(source, target, originals)
        lines.update({slot["clip_id"]: text for slot, text in zip(group, results, strict=True)})
    return {"lines": lines, "suggestion_id": None}


def paired_srt(project_id: str, revision: int, scene_start: float, payload: bytes) -> dict:
    from app.services.studio_captions import parse_subtitles

    project = studio_dialogue.current_project(project_id, revision)
    _, window, slots, _ = caption_slots(project, scene_start)
    cues = parse_subtitles(payload, "srt", sha256(payload).hexdigest())
    cues = [cue for cue in cues if cue["start"] * studio.RATE < window[1] and cue["end"] * studio.RATE > window[0]]
    if len(cues) != len(slots):
        raise ValueError("Import one translated cue for each reviewed subtitle in this scene.")
    lines = {}
    for slot, cue in zip(slots, sorted(cues, key=lambda item: (item["start"], item["end"])), strict=True):
        source = slot["evidence"]
        if max(abs(cue["start"] * studio.RATE - source.start_frame),
               abs(cue["end"] * studio.RATE - source.end_frame)) > round(0.04 * studio.RATE):
            raise ValueError("A translated cue differs from the reviewed source timing by more than 40 ms.")
        lines[slot["clip_id"]] = cue["text"]
    return {"lines": lines, "subtitle_sha256": sha256(payload).hexdigest()}


def compare(project: dict, scene_start: float, draft: studio_dubbing.DubbingDraft, identity: str,
            directory: Path, progress, version: str, build: str) -> dict:
    scene, window, slots, skipped = caption_slots(project, scene_start)
    voices = studio_dubbing.selected_voices()
    target = studio_dubbing.base_language(draft.language)
    by_id = {entry.clip_id: entry for entry in draft.turns}
    if set(by_id) != {slot["clip_id"] for slot in slots} or len(by_id) != len(draft.turns):
        raise ValueError("The subtitle draft no longer matches the saved scene.")
    if any(entry.turn.language.lower() != voices.get(entry.turn.voice_id, {}).get("language", "").lower()
           or studio_dubbing.base_language(entry.turn.language) != target or entry.turn.voice_profile_id
           for entry in draft.turns):
        raise ValueError("Choose an installed voice in the target language for every subtitle.")
    if len(project["assets"]) + len(slots) > 256 or len(project["clips"]) + len(slots) > 256 or len(project["tracks"]) >= 32:
        raise ValueError("This project has no space for an additional dub track and its takes.")
    prepared = studio_dubbing.preview_dir(project["id"], identity)
    studio_dubbing.clean_previews(project["id"])
    prepared.mkdir(parents=True, mode=0o700)
    cache = studio.project_path(project["id"]) / "dubbing-checkpoints"
    background_tracks, background_clips, background_assets = [], [], []
    if draft.background_track_id:
        source_ids = {clip for slot in slots for clip in slot["evidence"].source_clip_ids}
        bed = next((item for item in project["tracks"] if item["id"] == draft.background_track_id), None)
        background_clips = [clip for clip in project["clips"] if clip["track_id"] == draft.background_track_id]
        if not bed or not background_clips or any(clip["id"] in source_ids for clip in background_clips):
            shutil.rmtree(prepared, ignore_errors=True)
            raise ValueError("Choose a separate ambience track, without the caption source clips.")
        background_tracks = [{**bed, "muted": False}]
        ids = {clip["asset_id"] for clip in background_clips}
        background_assets = [asset for asset in project["assets"] if asset["id"] in ids]
    track = {"id": uuid4().hex, "name": f"Dub · {target}", "muted": False}
    takes, clips, paths, checks = [], [], {}, []
    files = {mode: directory / f"{identity}-{mode}.wav" for mode in ("original", "dubbed")}
    try:
        for index, slot in enumerate(slots, 1):
            entry = by_id[slot["clip_id"]]
            source = slot["evidence"]
            take = TurnDraft(turn=entry.turn, pronunciation=entry.pronunciation, pronunciation_ipa=entry.pronunciation_ipa)
            record, report, frames, reused = studio_voice_checks.verified_turn(cache, take, version, build)
            duration = (source.end_frame - source.start_frame) / studio.RATE
            studio_dubbing.fit({"in_point": 0, "out_point": duration}, frames, index)
            item, _, pcm = studio_dialogue.stage_turn(prepared, take, record, report, frames,
                                                     f"Subtitle {index} · {target}.wav", caption_origin=source)
            take_clip = studio.StudioClip(id=uuid4().hex, asset_id=item["id"], track_id=track["id"],
                                          start=source.start_frame / studio.RATE, out_point=item["duration"])
            takes.append(item)
            clips.append(take_clip.model_dump())
            paths[item["id"]] = pcm
            check = studio_voice_checks.inspect_take(frames, take) if draft.quality_check else None
            checks.append({"clip_id": slot["clip_id"], "duration": item["duration"], "reused": reused, "quality": check})
            progress(0.7 * index / len(slots))
        speech_track = {**project, "tracks": [*background_tracks, track], "clips": [*background_clips, *clips],
                        "assets": [*background_assets, *takes]}
        original = studio.render_audio(project, files["original"], "wav", lambda part: progress(0.7 + part * 0.15), window=window)
        dubbed = studio.render_audio(speech_track, files["dubbed"], "wav", lambda part: progress(0.85 + part * 0.15),
                                     window=window, prepared_pcm=paths)
        payload = {"schema": SCHEMA, "project_id": project["id"], "revision": project["revision"], "preview_id": identity,
                   "scene": scene, "target_language": target, "sample_rate": studio.RATE, "window": list(window),
                   "skipped_cues": skipped, "mix": "speech-and-selected-bed" if background_tracks else "speech-only",
                   "background_sha256": [asset["sha256"] for asset in background_assets],
                   "turn_checks": [{**check, "quality": {key: value for key, value in check["quality"].items()
                                                       if key != "recognized_text"} if check["quality"] else None}
                                   for check in checks],
                   "variants": {"original": original, "dubbed": dubbed},
                   "takes": [{"asset_id": item["id"], "sha256": item["sha256"], "pcm_sha256": item["pcm_sha256"],
                              "origin": item["dialogue"]["take"]["caption_origin"]} for item in takes]}
        atomic_json(prepared / "caption-track.json", {"track": track, "clips": clips, "takes": takes})
        atomic_json(directory / f"{identity}.json", payload)
    except BaseException:
        shutil.rmtree(prepared, ignore_errors=True)
        for path in files.values():
            path.unlink(missing_ok=True)
        raise
    return {"extension": "wav", "preview_id": identity, "scene": scene, "target_language": target,
            "original_languages": sorted({slot["language"] for slot in slots}), "speech_only": not background_tracks,
            "subtitle_track": True,
            "variants": payload["variants"], "clipped": dubbed["clipped"], "turn_checks": checks}


def apply(project_id: str, request: studio_dubbing.ApplyDubbing) -> dict:
    project = studio_dialogue.current_project(project_id, request.revision)
    prepared = studio_dubbing.preview_dir(project_id, request.preview_id)
    output = studio.project_path(project_id) / "output"
    report = json.loads((output / f"{request.preview_id}.json").read_bytes())
    if (report.get("schema"), report.get("project_id"), report.get("revision"), report.get("preview_id")) != (
        SCHEMA, project_id, request.revision, request.preview_id):
        raise ValueError("The subtitle dubbing preview belongs to a different project revision.")
    for mode in ("original", "dubbed"):
        if sha256_file(output / f"{request.preview_id}-{mode}.wav") != report["variants"][mode]["sha256"]:
            raise ValueError("The auditioned WAV changed. Render both versions again.")
    payload = json.loads((prepared / "caption-track.json").read_bytes())
    document = studio_dialogue.document_for(project)
    track = studio.StudioTrack.model_validate({**payload["track"], "muted": True})
    document.tracks.append(track)
    clips = [studio.StudioClip.model_validate(clip) for clip in payload["clips"]]
    assets = {item["id"]: item for item in payload["takes"]}
    _, _, slots, _ = caption_slots(project, report["scene"]["start"])
    cue_hashes = {slot["evidence"].cue_sha256: slot["evidence"] for slot in slots}
    with ExitStack() as stack:
        staging = studio_dialogue.media_staging(stack, project_id)
        staged = []
        for clip, claim in zip(clips, report["takes"], strict=True):
            item = assets[clip.asset_id]
            source = DialogueSource.model_validate(item["dialogue"])
            origin = source.take.caption_origin
            if (clip.track_id != track.id or clip.asset_id != claim["asset_id"] or origin is None
                    or cue_hashes.get(origin.cue_sha256) != origin or origin.model_dump() != claim["origin"]
                    or round(clip.start * studio.RATE) != origin.start_frame or clip.in_point != 0
                    or clip.out_point != item["duration"] or round(studio.clip_end(clip.model_dump()) * studio.RATE) > origin.end_frame + 1):
                raise ValueError("A dubbed take no longer matches its audited subtitle placement.")
            original, pcm = (staging / (clip.asset_id + suffix) for suffix in (".wav", "-pcm.wav"))
            for path, digest in ((original, claim["sha256"]), (pcm, claim["pcm_sha256"])):
                shutil.copyfile(prepared / path.name, path)
                if sha256_file(path) != digest:
                    raise ValueError("The generated caption take changed. Render the scene again.")
            studio_dialogue.check_packaged_source(original, source)
            staged.append((item, original, pcm))
        document.clips.extend(clips)
        return studio.save_project(project_id, request.revision, document, f"Added subtitle dub · {report['target_language']}",
                                   prepared_media=tuple(staged))
