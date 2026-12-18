"""Local session receipts and clip decisions tied to rendered samples."""
from __future__ import annotations

from contextlib import ExitStack, closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import sqlite3

from app.config import DATA_DIR
from app.models.ai_governance import DecisionEvidence, HumanDecision, RenderGovernance
from app.models.studio_dialogue import VoiceEvidence
from app.services.studio_file_identity import canonical


class DecisionConflict(ValueError):
    pass


def digest(value) -> str:
    return sha256(canonical(value)).hexdigest()


def voice_license(declaration: dict | None) -> dict:
    return {"status": "operator-declared", **declaration} if declaration else {"status": "unrecorded"}


def model_evidence(voice: dict) -> dict:
    engine = voice.get("engine")
    # Older IPA receipts used the installed voice identifier as the model field.
    model = (voice.get("model") or None) if engine not in {"macos", "macos-ipa"} else None
    return {
        "engine": engine,
        "runtime_version": voice.get("engine_version") or None,
        "identifier": model,
        "revision": (voice.get("model_revision") or None) if model else None,
        "status": "observed" if model else "not-exposed",
        "execution": voice.get("execution"),
    }


def bind(render_id, record, session_id, origin_render, declaration) -> dict:
    payload = {
        "session_id": session_id, "origin_render_id": origin_render,
        "turn": record["turn"], "voice_license": declaration,
        "start_frame": record["start_frame"], "end_frame": record["end_frame"],
    }
    value = digest({
        **payload, "render_id": render_id, "voice": VoiceEvidence.model_validate(record["voice"]).model_dump(),
        "input_sha256": record["input_sha256"], "pcm_sha256": record["pcm_sha256"],
    })
    return RenderGovernance(**payload, binding_sha256=value).model_dump()


def clip_binding(render_id: str, record: dict) -> dict:
    value = record.get("governance")
    if value is None:
        return bind(render_id, record, render_id, render_id, None)
    if value != bind(render_id, record, value["session_id"], value["origin_render_id"], value.get("voice_license")):
        raise ValueError("The clip provenance does not match the rendered turn.")
    return value


def check_decision(render_id: str, turn: int, decision: DecisionEvidence) -> None:
    fields = decision.model_dump(exclude={"event_sha256"})
    if decision.event_sha256 != digest({"render_id": render_id, "turn": turn, **fields}):
        raise ValueError("The local decision fingerprint does not match its record.")


def _db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA_DIR / "dialogue-governance.sqlite3", timeout=10)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS decisions (
            render TEXT NOT NULL, turn INTEGER NOT NULL, ordinal INTEGER NOT NULL,
            evidence TEXT NOT NULL, PRIMARY KEY(render, turn, ordinal)
        )
    """)
    return connection


def _history(connection, render_id, turn):
    history = []
    preceding = None
    for row in connection.execute(
        "SELECT evidence FROM decisions WHERE render=? AND turn=? ORDER BY ordinal", (render_id, turn),
    ):
        decision = DecisionEvidence.model_validate_json(row[0])
        check_decision(render_id, turn, decision)
        if decision.preceding_sha256 != preceding:
            raise ValueError("The local decision history is incomplete.")
        history.append(decision.model_dump())
        preceding = decision.event_sha256
    return history


def source_decision(render_id: str, record: dict) -> dict | None:
    binding = clip_binding(render_id, record)
    with closing(_db()) as connection:
        events = _history(connection, render_id, record["turn"])
    return events[-1] if events and events[-1]["binding_sha256"] == binding["binding_sha256"] else None


def _session(report, connection) -> dict:
    render_id = report["render_id"]
    turns = []
    for record in report["turns"]:
        binding = clip_binding(render_id, record)
        history = [event for event in _history(connection, render_id, record["turn"])
                   if event["binding_sha256"] == binding["binding_sha256"]]
        turns.append({
            "turn": record["turn"], "role": "speech-synthesis",
            "model": model_evidence(record["voice"]), "voice": {
                key: record["voice"].get(key) for key in ("voice_id", "voice_name", "voice_profile_id", "language")
            },
            "voice_license": voice_license(binding["voice_license"]),
            "pcm_sha256": record["pcm_sha256"], "input_sha256": record["input_sha256"],
            "start_frame": record["start_frame"], "end_frame": record["end_frame"],
            "provenance": binding, "latest_decision": history[-1] if history else None,
            "decisions": history,
        })
    return {
        "schema": "audioenhancermax.dialogue-governance/v1",
        "session_id": report.get("session_id", render_id),
        "render_id": render_id, "previous_render_id": report["previous_render_id"],
        "execution": "local", "app_version": report["version"], "app_build": report["build"],
        "audio_sha256": report["audio_sha256"], "created_at": report["created_at"],
        "turns": turns,
    }


def session_report(render_id: str) -> dict:
    from app.services import dialogue

    with ExitStack() as stack, closing(_db()) as connection:
        _, report = dialogue.open_dialogue_render(stack, render_id)
        return _session(report, connection)


def record_decision(render_id: str, turn: int, request: HumanDecision) -> dict:
    from app.services import dialogue

    with ExitStack() as stack, closing(_db()) as connection, connection:
        audio, report = dialogue.open_dialogue_render(stack, render_id)
        selected = next((record for record in report["turns"] if record["turn"] == turn), None)
        if selected is None:
            raise ValueError("Select a turn from this render.")
        binding = clip_binding(render_id, selected)["binding_sha256"]
        if binding != request.binding_sha256:
            raise DecisionConflict("The rendered turn changed. Reopen its evidence before deciding.")
        dialogue.read_turn_frames(audio, selected)
        connection.execute("BEGIN IMMEDIATE")
        history = _history(connection, render_id, turn)
        latest = history[-1] if history else None
        previous = latest["event_sha256"] if latest else None
        if previous != request.expected_event_sha256:
            raise DecisionConflict("The decision changed. Refresh the turn evidence.")
        if latest and latest["decision"] == request.decision:
            return _session(report, connection)
        if len(history) >= 100:
            raise ValueError("This rendered turn has reached its decision history limit.")
        fields = {
            "decision": request.decision, "binding_sha256": binding,
            "preceding_sha256": previous, "actor": "local-operator",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        event = DecisionEvidence(**fields, event_sha256=digest({"render_id": render_id, "turn": turn, **fields}))
        connection.execute("INSERT INTO decisions VALUES (?, ?, ?, ?)",
                           (render_id, turn, len(history) + 1, event.model_dump_json()))
        return _session(report, connection)
