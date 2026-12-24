"""Local speech checks and reusable verified renders for production workflows."""

from contextlib import ExitStack
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import unicodedata

import numpy as np
from scipy.signal import resample_poly

from app.models.schemas import DialogueRequest
from app.models.studio_dialogue import TurnDraft
from app.services import dialogue, tts
from app.services.artifact_store import atomic_json


def verified_turn(directory: Path, draft: TurnDraft, version: str, build: str) -> tuple:
    """Reuse a whole, validated single-take render with matching offline settings."""
    from app.models.studio_dialogue import RenderId
    from pydantic import TypeAdapter

    turn = draft.turn
    identity = {"draft": draft.model_dump(mode="json"), "build": build, "os": platform.mac_ver()[0]}
    key = sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    entry = directory / f"{key}.json"
    try:
        render_id = TypeAdapter(RenderId).validate_python(json.loads(entry.read_bytes())["render_id"])
        with ExitStack() as stack:
            record, report, frames = next(dialogue.verified_render_turns(
                stack, render_id, [turn], draft.pronunciation, draft.pronunciation_ipa,
            ))
        if report["build"] == build:
            return record, report, frames, True
    except (OSError, KeyError, TypeError, ValueError):
        pass

    request = DialogueRequest(turns=[turn], pronunciation=draft.pronunciation, pronunciation_ipa=draft.pronunciation_ipa)
    rendered = dialogue.render_dialogue(
        request, version=version, build=build,
        render_turn=partial(dialogue._synthesize_turn, synthesize=partial(tts._synthesize_passage, offline=True)),
    )
    render_id = rendered["render_id"]
    with ExitStack() as stack:
        record, report, frames = next(dialogue.verified_render_turns(
            stack, render_id, [turn], draft.pronunciation, draft.pronunciation_ipa,
        ))
    atomic_json(entry, {"render_id": render_id})
    return record, report, frames, False


def _units(text: str, language: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    if language in {"ja", "zh", "th", "lo", "km", "my"}:
        return [ch for ch in normalized if unicodedata.category(ch)[0] in "LMN"]
    return re.findall(r"[^\W_]+(?:[’'][^\W_]+)*", normalized.replace("’", "'"))


def compare_words(expected: str, recognized: str, language: str) -> float | None:
    reference, heard = _units(expected, language), _units(recognized, language)
    if not reference:
        return None
    costs = list(range(len(heard) + 1))
    for index, word in enumerate(reference, 1):
        next_costs = [index]
        for column, match in enumerate(heard, 1):
            next_costs.append(min(next_costs[-1] + 1, costs[column] + 1,
                                  costs[column - 1] + (word != match)))
        costs = next_costs
    return round(costs[-1] / len(reference), 3)


def inspect_take(frames: np.ndarray, draft: TurnDraft) -> dict:
    from app.services.transcription import transcribe_solo_audio

    fraction = round(float(np.count_nonzero(np.abs(frames.astype(np.int32)) >= 32767) / len(frames)), 6)
    signal = {"full_scale_fraction": fraction, "duration_seconds": len(frames) / dialogue.RATE}
    language = draft.turn.language.lower().split("-")[0]
    try:
        pcm = resample_poly(frames.astype(np.float32) / 32768, 2, 3)
        transcript = transcribe_solo_audio(pcm, language)
    except (OSError, RuntimeError, ValueError):
        return {**signal, "status": "indeterminate", "reason": "Local speech recognition unavailable"}
    segments = transcript["segments"]
    text = " ".join(segment["text"].strip() for segment in segments)
    steps, _ = dialogue.draft_plan(draft.turn, draft.pronunciation, draft.pronunciation_ipa)
    expected = " ".join(value["text"] if isinstance(value, dict) else value
                        for _, value in steps if not isinstance(value, int))
    distance = compare_words(expected, text, language)
    status = "indeterminate" if not text or distance is None else (
        "review" if distance > 0.15 or fraction > 0.001 else "text-match"
    )
    return {**signal, "status": status, "difference_ratio": distance, "recognized_text": text,
            "model": transcript["model"], "runtime": transcript["runtime"],
            "start": min((segment["start"] for segment in segments), default=None),
            "end": max((segment["end"] for segment in segments), default=None)}
