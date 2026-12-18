"""Render independently editable dialogue turns with installed local voices."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import re
import tempfile

import numpy as np
import soundfile as sf

from app.models.schemas import DialogueRequest, DialogueTurn
from app.services import dialogue_governance, dialogue_pronunciation as pronunciation, ipa_voice
from app.services.tts import LocalSpeechUnavailable, _synthesize_passage
from app.utils.audio_io import generate_file_id, get_output_path
from app.utils.signal_processing import resample_audio

RATE = 24_000
BETWEEN_TURNS_MS = 180
MAX_FRAMES = 15 * 60 * RATE
_PAUSES = {"pause": 350, "long pause": 850}
_STYLES = {"neutral", "calm", "energetic", "expressive"}
_TAG = re.compile(r"\[([^\[\]\r\n]*)\]|[\[\]]")
_MANIFEST = "aemax.dialogue.v1"
SpeechStep = tuple[str, str | int | pronunciation.AttributedSpeech]


def _pronunciation_rules(source: str) -> tuple[re.Pattern | None, dict[str, str]]:
    rules: dict[str, str] = {}
    for number, line in enumerate(source.splitlines(), 1):
        if not line.strip():
            continue
        term, operator, spoken = (part.strip() for part in line.partition("="))
        if not operator or not term or not spoken or "=" in spoken or "[" in spoken or "]" in spoken:
            raise ValueError(f"Pronunciation line {number} requires Word = Spoken form.")
        if term in rules:
            raise ValueError(f"Pronunciation line {number} repeats a term.")
        rules[term] = spoken
    return pronunciation.term_pattern(rules), rules


def _directions(
    text: str, pattern: re.Pattern | None, rules: dict[str, str],
    ipa_rules: dict[str, tuple[str, str]] | None = None,
) -> tuple[list[SpeechStep], list[str]]:
    steps: list[SpeechStep] = []
    tags: list[str] = []
    style, start = "neutral", 0
    controls = list(_TAG.finditer(text))
    if len(controls) > 12:
        raise ValueError("Use up to 12 directions in a single turn.")
    for control in [*controls, None]:
        passage = text[start:control.start() if control else len(text)].strip()
        if passage:
            spoken = pronunciation.attribute(passage, pattern, rules, ipa_rules or {})
            if len(spoken["text"] if isinstance(spoken, dict) else spoken) > 2000:
                raise ValueError("Shorten the turn after applying pronunciation rules.")
            steps.append((style, spoken))
        if control is None:
            break
        tag = " ".join((control.group(1) or "").lower().split())
        if tag in _PAUSES:
            steps.append(("pause", _PAUSES[tag]))
        elif tag in _STYLES:
            style = tag
        else:
            raise ValueError("Use [pause], [long pause], [neutral], [calm], [energetic] or [expressive].")
        tags.append(tag)
        start = control.end()
    if not any(not isinstance(value, int) for _, value in steps):
        raise ValueError("Enter text for the speaker to read.")
    return steps, tags


def _steps_hash(turn: DialogueTurn, steps: list[SpeechStep]) -> str:
    synthesis_input = [turn.voice_id, turn.language, turn.voice_profile_id, steps]
    encoded = json.dumps(synthesis_input, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def plan_turn(turn: DialogueTurn, pattern, aliases, ipa_scopes) -> tuple[list[SpeechStep], list[str]]:
    language = ipa_voice.language_for(turn.voice_id, turn.language)
    entries = pronunciation.for_language(ipa_scopes, language)
    steps, tags = _directions(turn.text, pattern, aliases, entries)
    is_ipa = ipa_voice.is_ipa_voice(turn.voice_id)
    if is_ipa and turn.voice_profile_id:
        raise ValueError("Select the installed IPA voice without a personal voice profile.")
    if not is_ipa and any(isinstance(value, dict) for _, value in steps):
        raise ValueError("Choose a local macOS IPA voice for this turn to apply the matched IPA rule.")
    return steps, tags


def draft_plan(turn: DialogueTurn, aliases: str, ipa: str) -> tuple[list[SpeechStep], list[str]]:
    pattern, rules = _pronunciation_rules(aliases)
    return plan_turn(turn, pattern, rules, pronunciation.parse(ipa))


def _file_sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _pcm_sha256(frames: np.ndarray) -> str:
    return hashlib.sha256(frames.astype("<i2", copy=False).tobytes()).hexdigest()


def _silence(milliseconds: int) -> np.ndarray:
    return np.zeros(round(milliseconds * RATE / 1000), dtype=np.int16)


def _pcm(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    mono = np.asarray(audio, dtype=np.float32)
    if mono.ndim == 2:
        mono = mono.mean(axis=1)
    if mono.ndim != 1 or len(mono) < 2 or not np.isfinite(mono).all():
        raise LocalSpeechUnavailable("The selected voice produced invalid audio.")
    audible = np.flatnonzero(np.abs(mono) >= (1 / 32768))
    if not audible.size:
        raise LocalSpeechUnavailable("The selected voice produced silence.")
    mono = mono[audible[0]:audible[-1] + 1]
    if len(mono) < 2:
        raise LocalSpeechUnavailable("The selected voice produced a clip that was too short.")
    normalized = resample_audio(mono, sample_rate, RATE)
    fade_frames = min(RATE // 200, len(normalized) // 2)
    if fade_frames:
        ramp = np.linspace(0, 1, fade_frames, dtype=np.float32)
        normalized[:fade_frames] *= ramp
        normalized[-fade_frames:] *= ramp[::-1]
    return np.rint(np.clip(normalized * 32768, -32768, 32767)).astype(np.int16)


def _synthesize_turn(turn: DialogueTurn, steps: list[SpeechStep], synthesize=None, *, preview=None) -> tuple[np.ndarray, dict]:
    synthesize = synthesize or _synthesize_passage
    parts = []
    voice = {}
    sample_count = 0
    for style, value in steps:
        if preview:
            preview.check()
        if isinstance(value, int):
            frames = _silence(value)
        else:
            if ipa_voice.is_ipa_voice(turn.voice_id):
                audio, rate, metadata = ipa_voice.synthesize(value, turn.voice_id, style)
            else:
                audio, rate, metadata = synthesize(
                    value, language=turn.language, voice_id=turn.voice_id, style=style,
                    voice_profile_id=turn.voice_profile_id, apply_style_tempo=False,
                )
            frames = _pcm(audio, rate)
            observed_voice = {
                "voice_id": metadata.get("voice_id") or turn.voice_id,
                "voice_name": metadata.get("voice_profile_name") or metadata.get("voice_name"),
                "voice_profile_id": metadata.get("voice_profile_id"),
                "engine": metadata["engine"],
                "engine_version": metadata.get("engine_version"),
                "model": metadata.get("model"),
                "model_revision": metadata.get("model_revision"),
                "execution": metadata["execution"],
                "language": metadata.get("language", turn.language),
            }
            if voice and observed_voice != voice:
                raise LocalSpeechUnavailable("The voice runtime changed during this turn. Render it again.")
            voice = observed_voice
        sample_count += len(frames)
        if sample_count > MAX_FRAMES:
            raise ValueError("The rendered dialogue exceeds 15 minutes.")
        parts.append(frames)
        if preview:
            preview.pcm(frames)
    return np.concatenate(parts), voice


def open_dialogue_render(stack: ExitStack, render_id: str, build: str | None = None) -> tuple[sf.SoundFile, dict]:
    try:
        evidence = json.loads(get_output_path(render_id, "_dialogue", ".json").read_text(encoding="utf-8"))
        path = get_output_path(render_id, "_dialogue")
        source = stack.enter_context(path.open("rb"))
        if (
            evidence["schema"] != _MANIFEST or evidence["render_id"] != render_id
            or (build is not None and evidence["build"] != build)
            or hashlib.file_digest(source, "sha256").hexdigest() != evidence["audio_sha256"]
        ):
            raise ValueError("The render no longer matches its report.")
        source.seek(0)
        audio = stack.enter_context(sf.SoundFile(source))
        if audio.samplerate != RATE or audio.channels != 1 or audio.subtype != "PCM_16":
            raise ValueError("The render uses a different audio format.")
        return audio, evidence
    except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        raise ValueError("The dialogue render is unavailable or has changed. Render it again.") from exc


def read_turn_frames(audio: sf.SoundFile, prior: dict) -> np.ndarray:
    start, end = prior["start_frame"], prior["end_frame"]
    if not 0 <= start < end <= len(audio):
        raise ValueError("The dialogue render has invalid turn boundaries. Render it again.")
    audio.seek(start)
    length = end - start
    frames = audio.read(length, dtype="int16")
    if len(frames) != length or _pcm_sha256(frames) != prior["pcm_sha256"]:
        raise ValueError("The dialogue audio has changed. Render it again.")
    return frames


def verified_render_turns(stack: ExitStack, render_id: str, turns: list[DialogueTurn], aliases: str,
                          pronunciation_ipa: str = ""):
    audio, report = open_dialogue_render(stack, render_id)
    if len(report["turns"]) != len(turns):
        raise ValueError("The script no longer matches the number of rendered turns.")
    pattern, rules = _pronunciation_rules(aliases)
    ipa_scopes = pronunciation.parse(pronunciation_ipa)
    for index, (turn, record) in enumerate(zip(turns, report["turns"]), 1):
        steps, tags = plan_turn(turn, pattern, rules, ipa_scopes)
        binding = dialogue_governance.clip_binding(render_id, record)
        declared = turn.voice_license.model_dump() if turn.voice_license else None
        if (record["turn"] != index or binding["voice_license"] != declared
                or record["input_sha256"] != _steps_hash(turn, steps)
                or record["directions"] != tags or record.get("pronunciation") != pronunciation.evidence(steps)
                or (ipa_voice.is_ipa_voice(turn.voice_id) and record["voice"].get("engine") != ipa_voice.ENGINE)):
            raise ValueError(f"Turn {index} no longer matches its rendered script. Render it again.")
        yield record, report, read_turn_frames(audio, record)


def render_dialogue(request: DialogueRequest, *, version: str, build: str,
                    render_turn=None, continuity: dict | None = None, preview=None) -> dict:
    if continuity is not None and (len(request.turns) != 1 or request.previous_render_id or render_turn is None):
        raise ValueError("Preview one Studio turn at a time with continuity.")
    if request.regenerate_turn is not None and (
        not request.previous_render_id or request.regenerate_turn >= len(request.turns)
    ):
        raise ValueError("Select a turn in an existing mix to regenerate it.")
    if sum(len(turn.text) for turn in request.turns) > 12_000:
        raise ValueError("Use up to 12,000 script characters in a render.")

    pattern, rules = _pronunciation_rules(request.pronunciation)
    ipa_scopes = pronunciation.parse(request.pronunciation_ipa)
    plans = []
    for index, turn in enumerate(request.turns, 1):
        try:
            plans.append(plan_turn(turn, pattern, rules, ipa_scopes))
        except ValueError as exc:
            raise ValueError(f"Turn {index}. {exc}") from exc
    if sum(len(value["text"] if isinstance(value, dict) else value)
           for steps, _ in plans for _, value in steps if not isinstance(value, int)) > 12_000:
        raise ValueError("Use up to 12,000 script characters after applying pronunciation rules.")

    render_id = generate_file_id()
    session_id = getattr(preview, "id", None) or render_id
    destination = get_output_path(render_id, "_dialogue")
    report_path = get_output_path(render_id, "_dialogue", ".json")
    pause = _silence(BETWEEN_TURNS_MS)
    records = []

    with ExitStack() as stack:
        previous_audio, previous_turns = None, []
        if request.previous_render_id:
            try:
                previous_audio, previous_report = open_dialogue_render(stack, request.previous_render_id, build)
                previous_turns = previous_report["turns"]
            except ValueError as exc:
                raise ValueError("The previous mix is unavailable or has changed. Use Render from scratch.") from exc
        temporary = Path(stack.enter_context(tempfile.TemporaryDirectory(
            prefix=".dialogue-", dir=destination.parent,
        )))
        staged_audio, staged_report = temporary / "mix.wav", temporary / "report.json"
        with sf.SoundFile(staged_audio, "w", samplerate=RATE, channels=1, subtype="PCM_16") as mix:
            position = 0
            for index, (turn, (steps, tags)) in enumerate(zip(request.turns, plans)):
                if preview:
                    preview.check()
                    if index:
                        preview.pcm(pause)
                input_hash = _steps_hash(turn, steps)
                prior = previous_turns[index] if index < len(previous_turns) else None
                declaration = turn.voice_license.model_dump() if turn.voice_license else None
                prior_binding = dialogue_governance.clip_binding(request.previous_render_id, prior) if prior else None
                reused = index != request.regenerate_turn and bool(
                    prior and prior["input_sha256"] == input_hash and prior_binding["voice_license"] == declaration
                )
                if reused:
                    frames = read_turn_frames(previous_audio, prior)
                    voice = prior["voice"]
                else:
                    try:
                        if render_turn is not None:
                            frames, voice = render_turn(turn, steps)
                        elif preview:
                            frames, voice = _synthesize_turn(turn, steps, preview=preview)
                        else:
                            frames, voice = _synthesize_turn(turn, steps)
                    except (ValueError, LocalSpeechUnavailable) as exc:
                        raise type(exc)(f"Turn {index + 1}. {exc}") from exc
                if position + len(frames) + (len(pause) if index else 0) > MAX_FRAMES:
                    raise ValueError("The rendered dialogue exceeds 15 minutes.")
                if index:
                    mix.write(pause)
                    position += len(pause)
                if preview and (reused or render_turn is not None):
                    preview.pcm(frames)
                mix.write(frames)
                end = position + len(frames)
                records.append({
                    "turn": index + 1, "voice": voice, "directions": tags,
                    "input_sha256": input_hash, "reused": reused,
                    "start_frame": position, "end_frame": end,
                    "pcm_sha256": _pcm_sha256(frames),
                })
                origin = prior_binding["origin_render_id"] if reused else render_id
                records[-1]["governance"] = dialogue_governance.bind(
                    render_id, records[-1], session_id, origin, declaration,
                )
                if continuity is not None:
                    records[-1]["continuity"] = continuity
                applied = pronunciation.evidence(steps)
                if applied:
                    records[-1]["pronunciation"] = applied
                position = end

        report = {
            "schema": _MANIFEST, "render_id": render_id, "session_id": session_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "version": version, "build": build, "sample_rate": RATE,
            "between_turns_ms": BETWEEN_TURNS_MS, "frame_count": position,
            "audio_sha256": _file_sha256(staged_audio), "turns": records,
            "previous_render_id": request.previous_render_id,
        }
        if preview:
            report["stream"] = preview.evidence()
        staged_report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if preview:
            preview.check()
        staged_audio.replace(destination)
        try:
            staged_report.replace(report_path)
        except OSError:
            destination.unlink(missing_ok=True)
            raise

    return {
        "render_id": render_id, "audio_url": f"/outputs/{destination.name}",
        "report_url": f"/outputs/{report_path.name}", "duration": round(position / RATE, 2),
        "governance_url": f"/api/tts/dialogue/{render_id}/governance",
        "reused_turns": sum(record["reused"] for record in records),
        "ipa_matches": sum(record.get("pronunciation", {}).get("matches", 0) for record in records),
    }
