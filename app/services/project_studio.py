"""Local project revisions, portable assets and block-based Studio rendering."""
from __future__ import annotations

from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import shutil
import threading
from typing import Annotated, Literal
from uuid import uuid4
import zipfile

import av
import numpy as np
import soundfile as sf
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_serializer
from scipy.signal import butter, lfilter, sosfilt

from app.config import DATA_DIR, MAX_FILE_SIZE_MB, STUDIO_MEDIA_EXTENSIONS
from app.models.ai_governance import ReviewDecision
from app.models.studio_dialogue import DialogueReview as StudioSourceReview, DialogueSource
from app.models.studio_effects import EffectEvidence
from app.services.artifact_store import atomic_json, sha256_file
from app.services import studio_approvals, studio_captions, studio_file_identity, studio_signer_trust
from app.release import APP_BUILD, APP_VERSION


RATE = 48000
BLOCK = 65536
PEAK_FRAMES = 4096
MAX_SECONDS = 7200
MAX_HISTORY = 75
MAX_PORTABLE_MANIFEST_BYTES = 20 * 1024**2
MEDIA_EXTENSIONS = STUDIO_MEDIA_EXTENSIONS
IDENTITY = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
SECONDS = Annotated[float, Field(ge=0, le=MAX_SECONDS, allow_inf_nan=False)]
DB_LOCK = threading.RLock()


class StudioModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StudioTrack(StudioModel):
    id: IDENTITY
    name: str = Field(min_length=1, max_length=80)
    muted: bool = False


class GainPoint(StudioModel):
    time: SECONDS
    db: float = Field(ge=-60, le=12)


class StudioClip(StudioModel):
    id: IDENTITY
    asset_id: IDENTITY
    track_id: IDENTITY
    start: SECONDS = 0
    in_point: SECONDS = 0
    out_point: SECONDS
    fade_in: SECONDS = 0
    fade_out: SECONDS = 0
    gain_db: float = Field(default=0, ge=-60, le=12)
    clarity: float = Field(default=0, ge=0, le=100)
    warmth: float = Field(default=0, ge=0, le=100)
    echo: float = Field(default=0, ge=0, le=100)
    eq_hz: float = Field(default=2200, ge=350, le=10000)
    ratio: float = Field(default=1, ge=1, le=8)
    threshold_db: float = Field(default=-18, ge=-60, le=0)
    effects_bypass: bool = False
    automation: list[GainPoint] = Field(default_factory=list, max_length=100)
    dialogue_review: StudioSourceReview | None = None
    effect_review: StudioSourceReview | None = None


class StudioMarker(StudioModel):
    time: SECONDS
    label: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=1000)

    @model_serializer(mode="wrap")
    def serialize_marker(self, serialize):
        data = serialize(self)
        # Keep the canonical shape of existing timelines without marker notes.
        if not self.note:
            data.pop("note", None)
        return data


class StudioDocument(StudioModel):
    name: str = Field(min_length=1, max_length=80)
    tracks: list[StudioTrack] = Field(min_length=1, max_length=32)
    clips: list[StudioClip] = Field(default_factory=list, max_length=256)
    markers: list[StudioMarker] = Field(default_factory=list, max_length=128)
    bpm: float | None = Field(default=None, ge=30, le=300)
    aspect: Literal["wide", "tall"] = "wide"
    captions: list[studio_captions.CaptionCue] = Field(default_factory=list, max_length=studio_captions.MAX_CAPTIONS)


class StaleStudioProject(ValueError):
    pass


class MissingStudioMedia(FileNotFoundError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def studio_root() -> Path:
    folder = DATA_DIR / "studio"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def project_path(project_id: str) -> Path:
    return studio_root() / project_id


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(studio_root() / "projects.sqlite3", timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, revision INTEGER NOT NULL, updated TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS revisions (
                project TEXT REFERENCES projects(id), revision INTEGER, document TEXT NOT NULL,
                label TEXT NOT NULL, time TEXT NOT NULL, PRIMARY KEY(project, revision)
            );
            CREATE TABLE IF NOT EXISTS assets (
                project TEXT REFERENCES projects(id), id TEXT, document TEXT NOT NULL,
                PRIMARY KEY(project, id)
            );
            CREATE TABLE IF NOT EXISTS dialogue_decisions (
                project TEXT REFERENCES projects(id) ON DELETE CASCADE, clip TEXT NOT NULL,
                revision INTEGER NOT NULL, document TEXT NOT NULL, PRIMARY KEY(project, clip, revision)
            );
            CREATE TABLE IF NOT EXISTS navigation (
                project TEXT PRIMARY KEY REFERENCES projects(id), document TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS studio_resume_positions (
                project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                revision INTEGER NOT NULL, time REAL NOT NULL, clip TEXT, asset TEXT,
                source_time REAL, opened_at TEXT
            );
            CREATE TABLE IF NOT EXISTS timeline_value_audit (
                project TEXT REFERENCES projects(id) ON DELETE CASCADE,
                revision INTEGER NOT NULL, action TEXT NOT NULL, time TEXT NOT NULL,
                change_count INTEGER NOT NULL, document TEXT NOT NULL, PRIMARY KEY(project, revision)
            );
            CREATE TABLE IF NOT EXISTS file_events (
                digest TEXT NOT NULL, id TEXT NOT NULL, document TEXT NOT NULL, PRIMARY KEY(digest, id)
            );
            CREATE TABLE IF NOT EXISTS local_file_events (
                digest TEXT NOT NULL, id TEXT NOT NULL, PRIMARY KEY(digest, id),
                FOREIGN KEY(digest, id) REFERENCES file_events(digest, id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS file_event_signatures (
                digest TEXT NOT NULL, id TEXT NOT NULL, fingerprint TEXT NOT NULL, document TEXT NOT NULL,
                PRIMARY KEY(digest, id, fingerprint),
                FOREIGN KEY(digest, id) REFERENCES file_events(digest, id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS identity_migrations (
                project TEXT PRIMARY KEY REFERENCES projects(id)
            );
            CREATE TABLE IF NOT EXISTS trusted_studio_signers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS studio_signer_keys (
                fingerprint TEXT PRIMARY KEY, signer_id TEXT NOT NULL REFERENCES trusted_studio_signers(id) ON DELETE CASCADE,
                confirmed_at TEXT NOT NULL, active INTEGER NOT NULL CHECK(active IN (0, 1))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS studio_active_signer_key ON studio_signer_keys(signer_id) WHERE active=1;
            CREATE TABLE IF NOT EXISTS studio_approvals (
                digest TEXT NOT NULL, id TEXT PRIMARY KEY, work TEXT NOT NULL, document TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS studio_approval_media ON studio_approvals(digest);
            CREATE INDEX IF NOT EXISTS studio_approval_work ON studio_approvals(work);
            CREATE TABLE IF NOT EXISTS studio_sync_cursors (
                signer_id TEXT NOT NULL, work TEXT NOT NULL, approval_id TEXT NOT NULL,
                PRIMARY KEY(signer_id, work)
            );
        """)
    except Exception:
        connection.close()
        raise
    return connection


def list_projects() -> list[dict]:
    with closing(connect()) as database:
        return [dict(row) for row in database.execute("SELECT * FROM projects ORDER BY updated DESC, id")]


def last_resumed_project() -> str | None:
    with closing(connect()) as database:
        row = database.execute(
            "SELECT project FROM studio_resume_positions WHERE opened_at IS NOT NULL "
            "ORDER BY opened_at DESC, project LIMIT 1"
        ).fetchone()
    return row["project"] if row else None


def _resume_position(database: sqlite3.Connection, project_id: str) -> sqlite3.Row | None:
    return database.execute("SELECT * FROM studio_resume_positions WHERE project=?", (project_id,)).fetchone()


def _resume_duration(document: dict) -> float:
    # Source-bound captions cannot extend past their projected clips.
    return max([0.0, *(clip_end(clip) for clip in document["clips"]),
                *(marker["time"] for marker in document["markers"]),
                *(cue["end"] for cue in document["captions"] if cue["asset_id"] is None)])


def _resume_time(position: sqlite3.Row | None, revision: int, document: dict, duration: float) -> float:
    if position is None:
        return 0.0
    if position["revision"] == revision or position["clip"] is None:
        return min(position["time"], duration)
    clip = next((clip for clip in document["clips"]
                 if clip["id"] == position["clip"] and clip["asset_id"] == position["asset"]), None)
    source_time = position["source_time"]
    if clip is None or source_time is None or not clip["in_point"] <= source_time < clip["out_point"]:
        return 0.0
    return min(duration, clip["start"] + (source_time - clip["in_point"]))


def _resume_snapshot(database: sqlite3.Connection, project_id: str) -> tuple[sqlite3.Row, dict]:
    row = database.execute(
        "SELECT projects.name, projects.revision, projects.updated, revisions.document "
        "FROM projects JOIN revisions ON revisions.project=projects.id AND revisions.revision=projects.revision "
        "WHERE projects.id=?",
        (project_id,),
    ).fetchone()
    if row is None:
        raise FileNotFoundError("Project not found.")
    return row, StudioDocument.model_validate_json(row["document"]).model_dump()


def _resume_clip_peaks(clip: dict, asset: dict) -> list[float]:
    peaks = asset.get("peaks")
    duration = asset.get("duration")
    if not isinstance(peaks, list) or not peaks or not isinstance(duration, (int, float)):
        return []
    if not math.isfinite(duration) or duration <= 0:
        return []
    first = len(peaks) * clip["in_point"] / duration
    last = min(len(peaks), len(peaks) * clip["out_point"] / duration)
    if last <= first:
        return []
    # Reuse the source's precomputed peak envelope. A maximum in each output
    # bin preserves short transients without decoding or returning media.
    bins = min(64, math.ceil(last) - math.floor(first))
    result = []
    for index in range(bins):
        begin = math.floor(first + (last - first) * index / bins)
        end = math.ceil(first + (last - first) * (index + 1) / bins)
        section = peaks[begin:end]
        if not section or any(not isinstance(peak, (int, float)) or not math.isfinite(peak) for peak in section):
            return []
        result.append(max(0.0, min(1.0, max(section))))
    return result


def resume_preview(project_id: str) -> dict:
    with DB_LOCK, closing(connect()) as database:
        row, document = _resume_snapshot(database, project_id)
        position = _resume_position(database, project_id)
        assets = {asset["id"]: asset for asset in read_assets(database, project_id)}
    duration = _resume_duration(document)
    tracks = {track["id"]: {"id": track["id"], "name": track["name"], "clips": []}
              for track in document["tracks"]}
    for clip in sorted(document["clips"], key=lambda clip: clip["start"]):
        asset = assets.get(clip["asset_id"], {})
        tracks[clip["track_id"]]["clips"].append({
            "id": clip["id"], "start": clip["start"], "end": clip_end(clip),
            "title": asset.get("name", "Audio clip"), "peaks": _resume_clip_peaks(clip, asset),
        })
    return {
        "id": project_id, "name": row["name"], "revision": row["revision"], "updated": row["updated"],
        "time": _resume_time(position, row["revision"], document, duration), "duration": duration,
        "tracks": list(tracks.values()),
        "markers": [{"id": f"marker-{index}", **marker, "note": marker.get("note", "")}
                    for index, marker in enumerate(document["markers"])],
    }


def save_resume_position(project_id: str, revision: int, time: float, opened: bool) -> dict:
    with edit_database() as (database, _):
        row, document = _resume_snapshot(database, project_id)
        if revision != row["revision"]:
            raise StaleStudioProject("The project changed before the playback position could be saved.")
        time = min(time, _resume_duration(document))
        anchor = next((clip for clip in document["clips"] if clip["start"] <= time < clip_end(clip)), None)
        clip_id, asset_id, source_time = (None, None, None)
        if anchor:
            clip_id, asset_id = anchor["id"], anchor["asset_id"]
            source_time = anchor["in_point"] + (time - anchor["start"])
        opened_at = datetime.now(timezone.utc).isoformat(timespec="microseconds") if opened else None
        database.execute(
            "INSERT INTO studio_resume_positions (project, revision, time, clip, asset, source_time, opened_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(project) DO UPDATE SET revision=excluded.revision, "
            "time=excluded.time, clip=excluded.clip, asset=excluded.asset, source_time=excluded.source_time, "
            "opened_at=COALESCE(excluded.opened_at, studio_resume_positions.opened_at)",
            (project_id, revision, time, clip_id, asset_id, source_time, opened_at),
        )
    return {"revision": revision, "time": time}


def create_project(name: str) -> dict:
    if not name.strip():
        raise ValueError("Give the project a name.")
    project_id = uuid4().hex
    document = StudioDocument(name=name.strip(), tracks=[StudioTrack(id="track-1", name="Audio 1")])
    stamp = now()
    with DB_LOCK, closing(connect()) as database, database:
        database.execute("INSERT INTO projects VALUES (?, ?, 1, ?)", (project_id, document.name, stamp))
        database.execute("INSERT INTO identity_migrations VALUES (?)", (project_id,))
        database.execute("INSERT INTO revisions VALUES (?, 1, ?, ?, ?)",
                         (project_id, document.model_dump_json(), "Created project", stamp))
    return get_project(project_id)


def media_paths(project_id: str, item: dict) -> tuple[Path, Path]:
    directory = project_path(project_id) / "media"
    identity = item["id"]
    return directory / (identity + item["suffix"]), directory / (identity + "-pcm.wav")


def read_assets(connection: sqlite3.Connection, project_id: str) -> list[dict]:
    return [json.loads(row["document"]) for row in connection.execute(
        "SELECT document FROM assets WHERE project=? ORDER BY rowid", (project_id,)
    )]


def get_project(project_id: str, revision: int | None = None, *, include_resume: bool = False) -> dict:
    with DB_LOCK, closing(connect()) as database:
        project = database.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if project is None:
            raise FileNotFoundError("Project not found.")
        selected = project["revision"] if revision is None else revision
        row = database.execute("SELECT document FROM revisions WHERE project=? AND revision=?",
                               (project_id, selected)).fetchone()
        if row is None:
            raise FileNotFoundError("Project revision not found.")
        assets = read_assets(database, project_id)
        history = [dict(item) for item in database.execute(
            "SELECT revision,label,time FROM revisions WHERE project=? ORDER BY revision DESC LIMIT ?",
            (project_id, MAX_HISTORY)
        )]
        steps = navigation_steps(database, project_id)
        position = _resume_position(database, project_id) if include_resume else None
    for item in assets:
        original, pcm = media_paths(project_id, item)
        item["available"] = original.is_file() and pcm.is_file()
        item["has_transcript"] = transcript_path(project_id, item["id"]).is_file()
    document = StudioDocument.model_validate_json(row["document"]).model_dump()
    result = {"id": project_id, "revision": selected, **document,
              "caption_timeline": studio_captions.project_captions(document), "assets": assets,
              "history": history, "can_undo": bool(steps["undo"]), "can_redo": bool(steps["redo"])}
    if include_resume:
        result["resume_time"] = _resume_time(position, selected, document, _resume_duration(document))
    return result


def navigation_steps(database, project_id):
    row = database.execute("SELECT document FROM navigation WHERE project=?", (project_id,)).fetchone()
    if row:
        return json.loads(row["document"])
    revisions = database.execute("SELECT revision FROM revisions WHERE project=? ORDER BY revision", (project_id,))
    return {"undo": [row["revision"] for row in revisions][:-1], "redo": []}


@contextmanager
def edit_database():
    with DB_LOCK, ExitStack() as cleanup:
        with closing(connect()) as database, database:
            database.execute("BEGIN IMMEDIATE")
            yield database, cleanup
        cleanup.pop_all()


def save_project(project_id: str, base_revision: int, document: StudioDocument | None, label: str,
                 *, preserve_review_history: bool = False, navigate: Literal["undo", "redo"] | None = None,
                 prepared_media: tuple = (), review_clip: str | None = None,
                 dialogue_decision: ReviewDecision = "approved", timeline_value_source: dict | None = None) -> dict:
    from app.services.studio_timeline_values import store_audit

    with edit_database() as (database, cleanup):
        row = database.execute("SELECT revision FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            raise FileNotFoundError("Project not found.")
        if row["revision"] != base_revision:
            raise StaleStudioProject("The project changed in another window. Reload the latest version.")
        steps = navigation_steps(database, project_id)
        preceding = database.execute("SELECT document FROM revisions WHERE project=? AND revision=?",
                                     (project_id, base_revision)).fetchone()
        previous_document = StudioDocument.model_validate_json(preceding["document"])
        if navigate:
            if not steps[navigate]:
                raise ValueError(f"No Studio edit is available to {navigate}.")
            target = steps[navigate].pop()
            steps["redo" if navigate == "undo" else "undo"].append(base_revision)
            snapshot = database.execute("SELECT document FROM revisions WHERE project=? AND revision=?",
                                        (project_id, target)).fetchone()
            document = StudioDocument.model_validate_json(snapshot["document"])
            label = f"{'Undo' if navigate == 'undo' else 'Redo'} · restored state from r{target}"
            preserve_review_history = True
        assets = read_assets(database, project_id)
        if len(assets) + len(prepared_media) > 256:
            raise ValueError("A Studio project can contain up to 256 media sources, including preserved takes.")
        for item, staged_original, staged_pcm in prepared_media:
            original, pcm = media_paths(project_id, item)
            for staged, destination in ((staged_original, original), (staged_pcm, pcm)):
                staged.rename(destination)
                cleanup.callback(destination.unlink, missing_ok=True)
            database.execute("INSERT INTO assets VALUES (?, ?, ?)",
                             (project_id, item["id"], json.dumps(item, ensure_ascii=False)))
            assets.append(item)
        validate_timeline(document, assets)
        stamp = now()
        next_revision = base_revision + 1
        refresh_source_reviews(document, previous_document, assets, review_clip, stamp, next_revision,
                               preserve_review_history, dialogue_decision, project_id)
        if review_clip is not None:
            checked_clip = next((clip for clip in document.clips if clip.id == review_clip), None)
            if checked_clip and checked_clip.dialogue_review:
                database.execute("INSERT INTO dialogue_decisions VALUES (?, ?, ?, ?)",
                                 (project_id, review_clip, next_revision, checked_clip.dialogue_review.model_dump_json()))
        if not preserve_review_history:
            previous_cues = {item.id: item for item in previous_document.captions}
            local_fields = {"reviewed", "reviewed_at", "edited"}
            for cue in document.captions:
                previous = previous_cues.get(cue.id)
                if previous and previous.reviewed and cue.reviewed:
                    same = cue.model_dump(exclude=local_fields) == previous.model_dump(exclude=local_fields)
                    cue.reviewed = same
                    cue.reviewed_at = previous.reviewed_at if same else None
                else:
                    cue.reviewed_at = stamp if cue.reviewed else None
        serialized = document.model_dump_json()
        if len(serialized.encode("utf-8")) > studio_captions.MAX_CAPTION_BYTES:
            raise ValueError("The Studio project document exceeds 4 MB.")
        studio_captions.project_captions(document.model_dump())
        if not navigate:
            steps["undo"].append(base_revision)
            steps["undo"] = steps["undo"][-(MAX_HISTORY - 1):]
            steps["redo"].clear()
        floor = next_revision - MAX_HISTORY
        database.execute("INSERT OR REPLACE INTO navigation VALUES (?, ?)", (project_id, json.dumps(steps)))
        database.execute("INSERT INTO revisions VALUES (?, ?, ?, ?, ?)",
                         (project_id, next_revision, serialized, label, stamp))
        database.execute("UPDATE projects SET name=?, revision=?, updated=? WHERE id=?",
                         (document.name, next_revision, stamp, project_id))
        # Undo and redo create audit revisions without consuming editable history.
        # Keep any older snapshot that either stack can still reach.
        keep = (*steps["undo"], *steps["redo"], next_revision)
        placeholders = ",".join("?" for _ in keep)
        database.execute(f"DELETE FROM revisions WHERE project=? AND revision<=? AND revision NOT IN ({placeholders})",
                         (project_id, floor, *keep))
        record_revision_activity(database, assets, previous_document, document, project_id, next_revision, label, stamp)
        store_audit(database, previous_document, document, project_id, next_revision, label, stamp, timeline_value_source)
    return get_project(project_id)


def validate_timeline(document: StudioDocument, assets: list[dict]) -> None:
    durations = {item["id"]: item["duration"] for item in assets}
    tracks = {track.id for track in document.tracks}
    if len(tracks) != len(document.tracks) or len({clip.id for clip in document.clips}) != len(document.clips):
        raise ValueError("Track and clip identifiers must be unique.")
    for clip in document.clips:
        length = clip.out_point - clip.in_point
        if (clip.track_id not in tracks or clip.asset_id not in durations or length < 0.01
                or clip.out_point > durations.get(clip.asset_id, 0) + 1 / RATE
                or clip.start + length > MAX_SECONDS
                or max(clip.fade_in, clip.fade_out) > length + 1 / RATE
                or any(point.time > length + 1 / RATE for point in clip.automation)):
            raise ValueError("A clip goes outside its media, track or project limits.")
    if len({cue.id for cue in document.captions}) != len(document.captions):
        raise ValueError("Subtitle identifiers must be unique.")
    if any(cue.asset_id is not None and
           (cue.asset_id not in durations or cue.end > durations[cue.asset_id] + 1 / RATE)
           for cue in document.captions):
        raise ValueError("A subtitle goes outside its source media.")


def refresh_source_reviews(document, previous_document, assets, review_clip, stamp, revision, restore, decision,
                           project_id):
    from app.services.studio_continuity import scene_at

    previous = {clip.id: clip for clip in previous_document.clips}
    old_muted = {track.id: track.muted for track in previous_document.tracks}
    muted = {track.id: track.muted for track in document.tracks}
    generated = {item["id"]: item for item in assets if item.get("dialogue") or item.get("sound_effect")}
    review_fields = {"dialogue_review", "effect_review"}
    markers = [marker.model_dump() for marker in document.markers]
    old_markers = [marker.model_dump() for marker in previous_document.markers]
    for clip in document.clips:
        asset = generated.get(clip.asset_id)
        old = previous.get(clip.id)
        if not asset or not asset.get("dialogue"):
            clip.dialogue_review = None
        if not asset or not asset.get("sound_effect"):
            clip.effect_review = None
        if not asset:
            continue
        field = "effect_review" if asset.get("sound_effect") else "dialogue_review"
        if clip.id == review_clip:
            if muted[clip.track_id]:
                raise ValueError("Unmute this track before reviewing the clip.")
            binding = None
            if field == "dialogue_review":
                payload = {
                    "project_id": project_id, "clip": clip.model_dump(exclude=review_fields),
                    "source_sha256": asset["sha256"], "studio_pcm_sha256": asset["pcm_sha256"],
                    "scene": scene_at(markers, clip.start).model_dump(),
                    "render_provenance": asset["dialogue"]["take"].get("governance"),
                }
                binding = hashlib.sha256(studio_file_identity.canonical(payload)).hexdigest()
            receipt = StudioSourceReview(
                revision=revision, reviewed_at=stamp, source_sha256=asset["sha256"],
                decision=decision if binding else "approved", binding_sha256=binding,
            )
            setattr(clip, field, receipt)
        elif not restore:
            intact = (old and old_muted[old.track_id] == muted[clip.track_id]
                      and old.model_dump(exclude=review_fields) == clip.model_dump(exclude=review_fields))
            if intact:
                intact = scene_at(old_markers, old.start) == scene_at(markers, clip.start)
            setattr(clip, field, getattr(old, field) if intact else None)


def dialogue_decisions(project_id: str, revision: int) -> dict:
    history: dict[str, list[dict]] = {}
    with DB_LOCK, closing(connect()) as database:
        rows = database.execute("SELECT clip, document FROM dialogue_decisions WHERE project=? AND revision<=? "
                                "ORDER BY revision", (project_id, revision))
        for row in rows:
            history.setdefault(row["clip"], []).append(json.loads(row["document"]))
    return history


def restore_project(project_id: str, base_revision: int, revision: int) -> dict:
    restored = get_project(project_id, revision)
    payload = {field: restored[field] for field in StudioDocument.model_fields}
    return save_project(project_id, base_revision, StudioDocument.model_validate(payload),
                        f"Restored revision {revision}", preserve_review_history=True)


def navigate_project(project_id: str, revision: int, direction: Literal["undo", "redo"]) -> dict:
    return save_project(project_id, revision, None, "", navigate=direction)


def record_revision_activity(db, assets, before, after, project_id, revision, label, stamp):
    def changes(previous, current):
        old = {item.id: item for item in previous}
        new = {item.id: item for item in current}
        return [item for key in old.keys() | new.keys() if old.get(key) != new.get(key)
                for item in (old.get(key), new.get(key)) if item is not None]

    digest_by_asset = {item["id"]: item["sha256"] for item in assets}
    clips = before.clips + after.clips
    track_changes = {track.id for track in changes(before.tracks, after.tracks)}
    cue_changes = changes(before.captions, after.captions)
    affected = {clip.asset_id for clip in changes(before.clips, after.clips)}
    affected.update(cue.asset_id for cue in cue_changes if cue.asset_id)
    timeline_cues = [cue for cue in cue_changes if not cue.asset_id]
    for clip in clips:
        if clip.track_id in track_changes or any(
            cue.start < clip.start + clip.out_point - clip.in_point and clip.start < cue.end
            for cue in timeline_cues
        ):
            affected.add(clip.asset_id)
    for digest in {digest_by_asset[asset] for asset in affected}:
        studio_file_identity.append(db, digest, {
            "project_id": project_id, "revision": revision, "action": label, "time": stamp, "target": "edit",
        })


def read_asset(project_id: str, asset_id: str) -> dict:
    with closing(connect()) as database:
        row = database.execute("SELECT document FROM assets WHERE project=? AND id=?",
                               (project_id, asset_id)).fetchone()
    if row is None:
        raise FileNotFoundError("Asset not found.")
    return json.loads(row["document"])


def copy_recording(source, destination: Path) -> str:
    digest = hashlib.sha256()
    size = 0
    with destination.open("wb") as stream:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            if size > MAX_FILE_SIZE_MB * 1024 * 1024:
                raise ValueError(f"Media exceeds the {MAX_FILE_SIZE_MB} MB import limit.")
            stream.write(chunk)
            digest.update(chunk)
    if size == 0:
        raise ValueError("The file is empty.")
    return digest.hexdigest()


def prepare_audio(source: Path, destination: Path) -> dict:
    """Decode by frame into reusable PCM and produce peak buckets in one pass."""
    peaks = []
    pending = np.empty(0, dtype=np.float32)
    count = 0
    try:
        with av.open(str(source), mode="r") as container:
            stream = next(iter(container.streams.audio), None)
            if stream is None:
                raise ValueError("This media has no supported audio track.")
            video = any(not bool(track.disposition & av.stream.Disposition.attached_pic)
                        for track in container.streams.video)
            resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
            with sf.SoundFile(destination, mode="w", samplerate=RATE, channels=2, format="WAV", subtype="PCM_24") as output:
                for frame in container.decode(stream):
                    count, pending = append_pcm(resampler.resample(frame), output, count, pending, peaks)
                count, pending = append_pcm(resampler.resample(None), output, count, pending, peaks)
    except av.error.FFmpegError as exc:
        raise ValueError("Could not decode this media as audio.") from exc
    if count < RATE // 100:
        raise ValueError("The source contains less than 10 ms of audio.")
    if pending.size:
        peaks.append(float(pending.max()))
    factor = max(1, math.ceil(len(peaks) / 4000))
    return {"duration": count / RATE, "video": video,
            "peaks": [round(float(max(peaks[index:index + factor])), 4) for index in range(0, len(peaks), factor)]}


def append_pcm(frames, output, count, pending, peaks):
    for frame in frames or ():
        samples = frame.to_ndarray()
        if not np.isfinite(samples).all():
            raise ValueError("The source contains invalid audio samples.")
        count += samples.shape[1]
        if count > RATE * MAX_SECONDS:
            raise ValueError("A Studio source can contain up to two hours of audio.")
        output.write(samples.T)
        levels = np.concatenate((pending, np.max(np.abs(samples), axis=0)))
        full = len(levels) // PEAK_FRAMES * PEAK_FRAMES
        if full:
            peaks.extend(np.clip(levels[:full].reshape(-1, PEAK_FRAMES).max(axis=1), 0, 1))
        pending = levels[full:]
    return count, pending


def import_asset(project_id: str, filename: str, source, relink_id: str | None = None, *,
                 shared=None, expected_signer: str | None = None, dialogue_source: DialogueSource | None = None,
                 effect_source: EffectEvidence | None = None) -> dict:
    state = get_project(project_id)
    old = read_asset(project_id, relink_id) if relink_id else None
    if not old and not shared and len(state["assets"]) >= 256:
        raise ValueError("A Studio project can contain up to 256 media sources.")
    display = Path(filename or "audio").name[:160]
    suffix = old["suffix"] if old else Path(display).suffix.lower()
    if suffix not in MEDIA_EXTENSIONS:
        raise ValueError("Choose a supported audio or video file.")
    identity = old["id"] if old else uuid4().hex
    item = {"id": identity, "name": display, "suffix": suffix}
    original, pcm = media_paths(project_id, item)
    original.parent.mkdir(parents=True, exist_ok=True)
    nonce = uuid4().hex
    staged_original = original.with_name(f".{nonce}-original{suffix}")
    staged_pcm = pcm.with_name(f".{nonce}-pcm.wav")
    try:
        digest = copy_recording(source, staged_original)
        if shared and digest != shared[0]:
            raise ValueError("The package media does not match the SHA-256 in its file identity.")
        if old and digest != old["sha256"]:
            raise ValueError("This file differs from the original. Choose the exact missing source.")
        metadata = prepare_audio(staged_original, staged_pcm)
        pcm_digest = sha256_file(staged_pcm)
        item.update(metadata, sha256=digest, pcm_sha256=pcm_digest)
        if dialogue_source is not None:
            from app.services.studio_dialogue import check_packaged_source
            check_packaged_source(staged_original, dialogue_source)
            item["dialogue"] = dialogue_source.model_dump()
        if effect_source is not None:
            from app.services.studio_effects import verify_effect
            verify_effect(staged_original, effect_source, verify_recipe=True)
            item["sound_effect"] = effect_source.model_dump()
        if old:
            item = {**old, "pcm_sha256": item["pcm_sha256"]}
        reused = False
        trust = None
        try:
            with DB_LOCK, closing(connect()) as database, database:
                if shared:
                    trust = studio_signer_trust.assess_import(database, digest, shared[2], expected_signer)
                    studio_approvals.merge(database, digest, shared[3])
                assets = read_assets(database, project_id)
                existing = next((asset for asset in assets if asset["sha256"] == digest), None) if shared else None
                if existing:
                    reused = True
                    item = existing
                    identity = existing["id"]
                    original, pcm = media_paths(project_id, item)
                elif not old and len(assets) >= 256:
                    raise ValueError("A Studio project can contain up to 256 media sources.")
                repaired = not reused or not original.is_file() or sha256_file(original) != digest or not pcm.is_file()
                if repaired:
                    staged_original.replace(original)
                    staged_pcm.replace(pcm)
                    item["pcm_sha256"] = pcm_digest
                    database.execute("INSERT OR REPLACE INTO assets VALUES (?, ?, ?)",
                                     (project_id, identity, json.dumps(item, ensure_ascii=False)))
                changed = False
                if shared:
                    changed = not studio_signer_trust.has_receipt(database, digest, shared[2])
                    for event, proofs in shared[1]:
                        changed |= studio_file_identity.append(database, digest, event, local=False)
                        event_id = studio_file_identity.event_id(digest, event)
                        for proof in proofs:
                            changed |= studio_file_identity.save_event_signature(database, digest, event_id, proof)
                if repaired or changed:
                    revision = database.execute("SELECT revision FROM projects WHERE id=?", (project_id,)).fetchone()["revision"]
                    label = ("Merged shared file history" if reused else "Imported file identity" if shared
                             else "Relinked source" if old else "Imported source")
                    studio_file_identity.append(database, digest, {
                        "project_id": project_id, "revision": revision, "time": now(), "action": label,
                        "target": f"key:{shared[2]}" if shared else identity,
                    })
        except Exception:
            if not old and not reused:
                original.unlink(missing_ok=True)
                pcm.unlink(missing_ok=True)
            raise
    finally:
        staged_original.unlink(missing_ok=True)
        staged_pcm.unlink(missing_ok=True)
    return {**item, "available": True, **({"reused": reused, "signer_trust": trust} if shared else {})}


def reopen_file_identity(project_id: str, upload, expected_fingerprint: str = "", expected_signer: str | None = None) -> dict:
    try:
        with zipfile.ZipFile(upload) as archive:
            digest, name, member, ledger, signer, approvals = studio_file_identity.read_package(
                archive, MEDIA_EXTENSIONS, MAX_FILE_SIZE_MB * 1024 * 1024, expected_fingerprint)
            with archive.open(member) as stream:
                item = import_asset(project_id, name, stream, shared=(digest, ledger, signer, approvals),
                                    expected_signer=expected_signer)
            return {**item, "signature": {"status": "verified", "fingerprint": signer,
                                         "expected_key_matched": bool(expected_fingerprint.strip())}}
    except (zipfile.BadZipFile, KeyError, RuntimeError) as exc:
        raise ValueError("The file is not a readable Studio file identity package.") from exc


def trusted_signers() -> list:
    with DB_LOCK, closing(connect()) as db:
        return studio_signer_trust.roster(db)


def update_trusted_signers(action, *args) -> list:
    with DB_LOCK, closing(connect()) as db, db:
        action(db, *args)
        return studio_signer_trust.roster(db)


def file_identity(project_id: str, asset_id: str) -> dict:
    key = studio_file_identity.signing_key(studio_root() / "identity-signing")
    identity = file_identity_snapshot(project_id, asset_id, key)
    fingerprints = {proof["fingerprint"] for event in identity["events"] for proof in event["signatures"]}
    with DB_LOCK, closing(connect()) as db:
        identity["event_signer_trust"] = studio_signer_trust.lookup(db, fingerprints)
    identity["approvals"] = studio_approvals.overview(identity["approvals"])
    return identity


def file_identity_snapshot(project_id: str, asset_id: str, key) -> dict:
    item = read_asset(project_id, asset_id)
    original = media_paths(project_id, item)[0]
    digest = item["sha256"]
    if not original.is_file() or sha256_file(original) != digest:
        raise MissingStudioMedia("Relink the exact original file before verifying its identity.")
    with DB_LOCK, closing(connect()) as db, db:
        # Older projects can contribute the adjacent revisions still retained by Studio.
        if not db.execute("SELECT 1 FROM identity_migrations WHERE project=?", (project_id,)).fetchone():
            assets = read_assets(db, project_id)
            previous = None
            for row in db.execute("SELECT * FROM revisions WHERE project=? ORDER BY revision", (project_id,)):
                current = StudioDocument.model_validate_json(row["document"])
                if previous is not None:
                    record_revision_activity(db, assets, previous, current, project_id,
                                             row["revision"], row["label"], row["time"])
                previous = current
            db.execute("INSERT INTO identity_migrations VALUES (?)", (project_id,))
        local_event_ids = {row["id"] for row in db.execute("SELECT id FROM local_file_events WHERE digest=?", (digest,))}
        history = studio_file_identity.signed_events(db, digest, key, local_event_ids)
        approvals = studio_approvals.read(db, digest)
    return {
        "schema": studio_file_identity.SCHEMA, "identity": f"sha256:{digest}", "sha256": digest,
        "filename": "".join("_" if char in "/\\\r\n\x00" else char for char in item["name"]),
        "c2pa": studio_file_identity.inspect(original, item["suffix"]),
        "events": history, "approvals": approvals, "local_event_ids": sorted(local_event_ids),
        "local_signer_fingerprint": studio_file_identity.key_fingerprint(key),
    }


def export_file_identity(project_id: str, asset_id: str, destination: Path):
    key = studio_file_identity.signing_key(studio_root() / "identity-signing")
    identity = file_identity_snapshot(project_id, asset_id, key)
    identity.pop("local_event_ids")
    identity.pop("local_signer_fingerprint")
    studio_approvals.size_limit(identity["approvals"])
    identity["register_signature"] = studio_file_identity.sign(key, [studio_file_identity.REGISTER_DOMAIN, identity])
    payload = studio_file_identity.canonical(identity)
    if len(payload) > studio_file_identity.LIMIT:
        raise ValueError("The file activity register exceeds 16 MB.")
    original = media_paths(project_id, read_asset(project_id, asset_id))[0]
    checksum = hashlib.sha256()
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(studio_file_identity.INDEX, payload)
        with original.open("rb") as source, archive.open("Media/" + identity["filename"], "w", force_zip64=True) as target:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                checksum.update(chunk)
                target.write(chunk)
    if checksum.hexdigest() != identity["sha256"]:
        raise MissingStudioMedia("The original changed while exporting its identity. Relink it and try again.")


def record_delivery(project: dict, label: str, target: str, asset_ids: set):
    digests = {item["sha256"] for item in project["assets"] if item["id"] in asset_ids}
    activity = {"project_id": project["id"], "revision": project["revision"], "action": label,
                "time": now(), "target": target}
    with DB_LOCK, closing(connect()) as db, db:
        for digest in digests:
            studio_file_identity.append(db, digest, activity)


def caption_export(project: dict, fmt: studio_captions.SubtitleFormat):
    cues = project["caption_timeline"]
    modes = [studio_captions.vtt_word_timing(cue) if fmt == "vtt" else "cue_only" for cue in cues]
    audible = {track["id"] for track in project["tracks"] if not track["muted"]}
    media_end = max((clip_end(clip) for clip in project["clips"] if clip["track_id"] in audible), default=None)
    assessment = studio_captions.export_preflight(project, fmt, modes, media_end)
    return cues, modes, assessment


def caption_report(project, fmt, payload, modes, assessment):
    assets = {asset["id"]: asset["sha256"] for asset in project["assets"]}
    originals = {cue["id"]: cue for cue in project["captions"]}
    cues = project["caption_timeline"]
    return {
        "schema_version": 3, "project_id": project["id"], "project_revision": project["revision"],
        "app_version": APP_VERSION, "app_build": APP_BUILD, "review_scope": "source_cue",
        "report_generated_at": now(), "review_identity_attested": False,
        "format": fmt, "export_sha256": studio_approvals.digest(payload),
        "cue_count": len(cues), "unreviewed_count": sum(not cue["reviewed"] for cue in cues),
        "without_timed_words_count": sum(not cue["words"] for cue in cues),
        "word_timing_downgraded_count": modes.count("cue_only_unrepresentable_words"),
        "preflight": assessment,
        "cues": [
            {**cue, "media_sha256": assets.get(cue["asset_id"]), "export_word_timing": mode,
             "file_identity": f"sha256:{assets[cue['asset_id']]}" if cue["asset_id"] in assets else None,
             "original_cue": originals[cue["id"]]}
            for cue, mode in zip(cues, modes)
        ],
    }


def approve_revision(project_id, asset_id, revision, fmt, parents, official):
    asset = read_asset(project_id, asset_id)
    digest = asset["sha256"]
    original = media_paths(project_id, asset)[0]
    if not original.is_file() or sha256_file(original) != digest:
        raise MissingStudioMedia("Relink the exact media before approving its revision.")
    with DB_LOCK:
        project = get_project(project_id)
        if project["revision"] != revision:
            raise StaleStudioProject("Studio changed since you opened the approval. Reload the current revision.")
        audible = {track["id"] for track in project["tracks"] if not track["muted"]}
        sources = {clip["asset_id"] for clip in project["clips"] if clip["track_id"] in audible}
        if sources != {asset_id}:
            raise ValueError("Approval requires the selected asset to be the only audible source in the timeline.")
        cues, modes, assessment = caption_export(project, fmt)
        if not cues or any(not cue["reviewed"] for cue in cues):
            raise ValueError("Review all visible subtitle cues before approving the export.")
        payload = studio_captions.format_subtitles(cues, fmt)
        report = caption_report(project, fmt, payload, modes, assessment)
        report["approval_media_sha256"] = digest
        key = studio_file_identity.signing_key(studio_root() / "identity-signing")
        with closing(connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            nodes = studio_approvals.read(db, digest, parents)
            by_id = {node["id"]: node for node in nodes}
            parents = sorted(set(parents))
            if any(parent not in by_id for parent in parents):
                raise StaleStudioProject("An approval parent is missing. Refresh the file identity.")
            if not parents and nodes:
                raise StaleStudioProject("Select a parent revision from the existing approval history.")
            work = by_id[parents[0]]["body"]["work_id"] if parents else uuid4().hex
            if official:
                heads, roots = studio_approvals.graph(nodes)
                active = sorted(node["id"] for node in heads if node["body"]["work_id"] == work)
                if roots.get(work) != studio_file_identity.key_fingerprint(key) or parents != active:
                    raise ValueError("The original approving key must include every current branch to designate an official revision.")
            node = studio_approvals.make(key, {
                "work_id": work, "parents": parents, "media_sha256": digest, "project_id": project_id,
                "revision": revision, "format": fmt, "action": "official" if official else "approved",
                "time": report["report_generated_at"],
            }, payload, studio_file_identity.canonical(report).decode("utf-8"))
            if node["id"] not in by_id:
                studio_approvals.graph([*nodes, node])
                studio_approvals.store(db, [node])
    return file_identity(project_id, asset_id)


def available_paths(project_id: str, item: dict) -> tuple[Path, Path]:
    original, pcm = media_paths(project_id, item)
    if not original.is_file() or not pcm.is_file():
        raise MissingStudioMedia(f"Relink the missing source: {item['name']}")
    return original, pcm


def checked_pcm(project_id: str, item: dict) -> Path:
    original, pcm = available_paths(project_id, item)
    if sha256_file(original) != item["sha256"] or (
        item.get("pcm_sha256") and sha256_file(pcm) != item["pcm_sha256"]
    ):
        raise MissingStudioMedia(f"Relink the changed source: {item['name']}")
    return pcm


def clip_end(clip: dict) -> float:
    return clip["start"] + clip["out_point"] - clip["in_point"]


def crossfades(clips: list[dict]) -> dict:
    """Only edge-to-edge overlaps on the same track make equal-power crossfades."""
    changes = {clip["id"]: [] for clip in clips}
    for index, earlier in enumerate(clips):
        for later in clips[index + 1:]:
            start, end = later["start"], clip_end(earlier)
            if (earlier["track_id"] == later["track_id"] and earlier["start"] < start < end
                    and end < clip_end(later)):
                changes[earlier["id"]].append((start, end, False))
                changes[later["id"]].append((start, end, True))
    return changes


class ClipRender:
    """Read sequential clip blocks, keeping filter state between audio blocks."""
    def __init__(self, clip: dict, stream, crossfade):
        self.clip = clip
        self.stream = stream
        self.crossfade = crossfade
        self.first = round(clip["start"] * RATE)
        self.last = round(clip_end(clip) * RATE)
        self.filters = []
        if clip["clarity"] and not clip["effects_bypass"]:
            self.filters.append((butter(1, clip["eq_hz"], "highpass", fs=RATE, output="sos"), clip["clarity"] / 100 * 0.4, None))
        if clip["warmth"] and not clip["effects_bypass"]:
            self.filters.append((butter(1, 210, "lowpass", fs=RATE, output="sos"), clip["warmth"] / 100 * 0.5, None))
        self.delay = np.zeros((int(RATE * 0.035), 2), dtype=np.float32) if clip["echo"] and not clip["effects_bypass"] else None
        self.compressor_state = np.zeros(1)
        self.compressor_alpha = math.exp(-1 / (RATE * 0.025))

    def apply(self, mix, block_start, block_end):
        first, last = max(block_start, self.first), min(block_end, self.last)
        if last <= first:
            return
        clip = self.clip
        offset = first - self.first
        self.stream.seek(min(len(self.stream), round(clip["in_point"] * RATE) + offset))
        audio = self.stream.read(last - first, dtype="float32", always_2d=True, fill_value=0)
        for index, (sos, gain, state) in enumerate(self.filters):
            if state is None:
                state = np.zeros((len(sos), 2, 2))
            filtered, state = sosfilt(sos, audio, axis=0, zi=state)
            audio += (filtered * gain).astype(np.float32)
            self.filters[index] = (sos, gain, state)
        if self.delay is not None:
            # Subtract a bounded, short delayed copy. This control reduces
            # short reflections conservatively and does not invoke an AI model.
            extended = np.concatenate((self.delay, audio), axis=0)
            delayed = extended[:len(audio)]
            self.delay = extended[-len(self.delay):].copy()
            audio -= delayed * (clip["echo"] / 100 * 0.14)

        if clip["ratio"] > 1 and not clip["effects_bypass"]:
            levels, self.compressor_state = lfilter(
                [1 - self.compressor_alpha], [1, -self.compressor_alpha],
                np.max(np.abs(audio), axis=1), zi=self.compressor_state,
            )
            decibels = 20 * np.log10(np.maximum(levels, 1e-6))
            reduction = np.maximum(decibels - clip["threshold_db"], 0) * (1 - 1 / clip["ratio"])
            audio *= (10 ** (-reduction / 20))[:, None]

        relative = np.arange(offset, offset + len(audio)) / RATE
        absolute = relative + clip["start"]
        env = np.full(len(audio), 10 ** (clip["gain_db"] / 20))
        if clip["fade_in"]:
            env *= np.clip(relative / clip["fade_in"], 0, 1)
        if clip["fade_out"]:
            length = clip["out_point"] - clip["in_point"]
            env *= np.clip((length - relative) / clip["fade_out"], 0, 1)
        if clip["automation"]:
            points = sorted((point["time"], point["db"]) for point in clip["automation"])
            times, levels = zip(*points)
            env *= 10 ** (np.interp(relative, times, levels) / 20)
        for start, end, incoming in self.crossfade:
            mask = (absolute >= start) & (absolute < end)
            angle = (absolute[mask] - start) / (end - start) * np.pi / 2
            env[mask] *= np.sin(angle) if incoming else np.cos(angle)
        mix[first - block_start:last - block_start] += audio * env[:, None]


def mix_blocks(project: dict, *, window=None, bypass_effects=False, prepared_pcm=None, block=BLOCK, check=None,
               preserve_state=False):
    """Render sequential stereo blocks using the same clip and track path for export and preview."""
    muted_tracks = {track["id"] for track in project["tracks"] if track["muted"]}
    clips = sorted(
        (clip for clip in project["clips"] if clip["track_id"] not in muted_tracks),
        key=lambda clip: clip["start"],
    )
    if not clips and not (preserve_state and window):
        raise ValueError("Add an unmuted audio clip before rendering.")
    assets = {item["id"]: item for item in project["assets"]}
    first, last = window or (0, round(max(map(clip_end, clips)) * RATE))
    audible = [clip for clip in clips if round(clip["start"] * RATE) < last
               and round(clip_end(clip) * RATE) > first
               and not (bypass_effects and assets[clip["asset_id"]].get("sound_effect"))]
    with ExitStack() as stack:
        fades = crossfades(clips)
        streams = {}
        for asset_id in dict.fromkeys(clip["asset_id"] for clip in audible):
            if check:
                check()
            prepared = (prepared_pcm or {}).get(asset_id)
            if prepared is not None and sha256_file(prepared) != assets[asset_id]["pcm_sha256"]:
                raise ValueError("A prepared Studio source no longer matches its audio evidence.")
            path = prepared if prepared is not None else checked_pcm(project["id"], assets[asset_id])
            streams[asset_id] = stack.enter_context(sf.SoundFile(path))
        renderers = [ClipRender(clip, streams[clip["asset_id"]], fades[clip["id"]]) for clip in audible]
        render_from = first
        if preserve_state and renderers:
            # Prime only clips that intersect the passage. Keep the full-render block grid.
            earliest = min(renderer.first for renderer in renderers)
            render_from = min(first, earliest) // block * block
        for offset in range(render_from, last, block):
            if check:
                check()
            stop = min(last, offset + block)
            mix = np.zeros((stop - offset, 2), dtype=np.float32)
            for renderer in renderers:
                renderer.apply(mix, offset, stop)
            if stop > first:
                yield mix[max(0, first - offset):], (stop - first) / (last - first)


def render_audio(project: dict, destination: Path, fmt: str, progress, *,
                 window: tuple[int, int] | None = None, bypass_effects: bool = False,
                 prepared_pcm: dict[str, Path] | None = None) -> dict:
    """Mix into a private temporary path without holding the complete project in RAM."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{uuid4().hex}.{fmt}")
    peak = 0.0
    frames = 0
    try:
        blocks = mix_blocks(project, window=window, bypass_effects=bypass_effects, prepared_pcm=prepared_pcm)
        with closing(blocks), sf.SoundFile(temporary, "w", RATE, 2, format=fmt.upper(), subtype="PCM_24") as output:
            for mix, fraction in blocks:
                peak = max(peak, float(np.max(np.abs(mix))))
                frames += len(mix)
                output.write(np.clip(mix, -1, 1))
                progress(fraction)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {"duration": frames / RATE, "peak": round(peak, 4), "clipped": peak > 1,
            "sha256": sha256_file(destination), "revision": project["revision"]}


def preview_mix(project: dict, preview) -> dict:
    """Audition a frozen revision as 16-bit PCM without modifying the project."""
    muted = {track["id"] for track in project["tracks"] if track["muted"]}
    active = {clip["asset_id"] for clip in project["clips"] if clip["track_id"] not in muted}
    source_hashes = {item["id"]: {"original": item["sha256"], "studio_pcm": item.get("pcm_sha256")}
                     for item in project["assets"] if item["id"] in active}
    document = {key: project[key] for key in StudioDocument.model_fields}
    blocks = mix_blocks(project, block=RATE // 5, check=preview.check)
    peak = 0.0
    with closing(blocks):
        for mix, _ in blocks:
            peak = max(peak, float(np.max(np.abs(mix))))
            preview.pcm(np.clip(np.rint(mix * 32768), -32768, 32767).astype(np.int16))
    return {"project_id": project["id"], "revision": project["revision"],
            "document_sha256": hashlib.sha256(studio_file_identity.canonical(document)).hexdigest(),
            "sources": source_hashes, "clipped": peak > 1, "duration": preview.frames / RATE}

def consolidate(project: dict, destination: Path, progress) -> dict:
    """Capture a portable folder as a ZIP, including the original byte-for-byte sources."""
    media = {item["id"]: item for item in project["assets"]}
    paths = [(identity, available_paths(project["id"], item)[0]) for identity, item in media.items()]
    files = [(identity, path, path.stat().st_size) for identity, path in paths]
    if sum(size for _, _, size in files) > 4 * 1024 ** 3:
        raise ValueError("The project sources exceed the 4 GB package limit.")
    portable = {key: project[key] for key in ("id", "revision", *StudioDocument.model_fields)}
    portable["clips"] = [{key: value for key, value in clip.items() if key != "effect_review"} for clip in project["clips"]]
    portable["schema_version"] = 1
    portable["assets"] = [
        {key: media[identity][key] for key in ("id", "name", "sha256", "suffix", "duration", "video")}
        | {"file": f"Media/{path.name}"}
        | ({"dialogue": media[identity]["dialogue"]} if media[identity].get("dialogue") else {})
        | ({"sound_effect": media[identity]["sound_effect"]} if media[identity].get("sound_effect") else {})
        for identity, path, _ in files
    ]
    manifest = json.dumps(portable, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(manifest) > MAX_PORTABLE_MANIFEST_BYTES:
        raise ValueError("The project manifest exceeds 20 MB.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{uuid4().hex}.zip")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("AudioEnhancerMAX Project/Project.json", manifest)
            for index, (identity, path, size) in enumerate(files):
                info = zipfile.ZipInfo.from_file(path, f"AudioEnhancerMAX Project/Media/{path.name}")
                if info.file_size != size:
                    raise MissingStudioMedia(f"Relink the changed source: {media[identity]['name']}")
                digest = hashlib.sha256()
                remaining = size
                with path.open("rb") as source, archive.open(info, "w") as member:
                    while remaining:
                        block = source.read(min(1024 * 1024, remaining))
                        if not block:
                            break
                        remaining -= len(block)
                        member.write(block)
                        digest.update(block)
                    changed = remaining or source.read(1) or digest.hexdigest() != media[identity]["sha256"]
                    if changed:
                        raise MissingStudioMedia(f"Relink the changed source: {media[identity]['name']}")
                progress((index + 1) / len(files))
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {"sha256": sha256_file(destination), "revision": project["revision"]}


def detect_silences(project_id: str, asset_id: str, progress) -> dict:
    asset = read_asset(project_id, asset_id)
    _, path = available_paths(project_id, asset)
    regions = []
    began = None
    window = RATE // 20
    with sf.SoundFile(path) as stream:
        total = len(stream)
        for start in range(0, total, window):
            samples = stream.read(window, dtype="float32", always_2d=True)
            quiet = np.sqrt(np.mean(np.square(samples))) < 0.0063
            if quiet and began is None:
                began = start
            if not quiet and began is not None:
                if start - began >= RATE * 0.4:
                    regions.append([began / RATE, start / RATE])
                began = None
            progress(min(1, (start + window) / total))
    if began is not None and total - began >= RATE * 0.4:
        regions.append([began / RATE, total / RATE])
    return {"asset_id": asset_id, "regions": regions[:2000]}


def studio_transcript(project_id: str, asset_id: str, progress, *, require_words: bool = False) -> dict:
    from app.services import transcription

    asset = read_asset(project_id, asset_id)
    pcm = checked_pcm(project_id, asset)
    cached = transcript_path(project_id, asset_id)
    if cached.is_file():
        try:
            data = json.loads(cached.read_text(encoding="utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict) and isinstance(data.get("segments"), list) and (not require_words or (
            data.get("schema_version") == 4 and data.get("source_sha256") == asset["sha256"]
            and data.get("pcm_sha256") == asset.get("pcm_sha256") and data.get("engine")
        )):
            return data
    transcription._init_model(local_only=require_words)
    if not callable(getattr(transcription._model, "transcribe", None)):
        raise ValueError("The local Whisper model could not be loaded.")
    progress(0.15)
    result = (transcription.transcribe_caption_audio(pcm, progress) if require_words
              else transcription._transcribe_faster_whisper(pcm))
    segments = [{key: part[key] for key in ("start", "end", "text", "words", "language") if key in part}
                for part in result["segments"]]
    data = {"schema_version": 4 if require_words else 2, "asset_id": asset_id,
            "segments": segments, "language": result.get("language"), "engine": transcription._model_label,
            "source_sha256": asset["sha256"], "pcm_sha256": asset.get("pcm_sha256")}
    atomic_json(cached, data)
    return data


def isolation_repository() -> Path | None:
    import importlib.util

    location = DATA_DIR / "models" / "demucs"
    if location.is_dir() and any(location.glob("*.th")) and all(
        importlib.util.find_spec(name) is not None for name in ("demucs", "torch", "torchaudio")
    ):
        return location
    return None


def isolate_voice(project_id: str, asset_id: str, progress) -> dict:
    repository = isolation_repository()
    if repository is None:
        raise ValueError("Voice isolation requires a local Demucs runtime and the htdemucs model.")
    from demucs.apply import apply_model
    from demucs.pretrained import get_model
    import torch
    import torchaudio

    item = read_asset(project_id, asset_id)
    if item["duration"] > 180:
        raise ValueError("Voice isolation is limited to sources of up to three minutes.")
    _, pcm = available_paths(project_id, item)
    audio, sr = sf.read(pcm, dtype="float32", always_2d=True)
    model = get_model("htdemucs", repo=repository).eval()
    waveform = torch.from_numpy(audio.T.copy())
    if sr != model.samplerate:
        waveform = torchaudio.functional.resample(waveform, sr, model.samplerate)
    progress(0.25)
    with torch.inference_mode():
        separated = apply_model(model, waveform.unsqueeze(0), device="cpu", progress=False)
    vocal = separated[0, list(model.sources).index("vocals")].numpy().T
    progress(0.85)
    import tempfile

    with tempfile.TemporaryFile() as stream:
        sf.write(stream, vocal, model.samplerate, format="WAV", subtype="PCM_24")
        stream.seek(0)
        base = Path(item["name"]).stem[:140]
        return import_asset(project_id, f"{base} - voice.wav", stream)


def studio_subtitles(project: dict, asset_id: str, progress) -> dict:
    transcript = studio_transcript(project["id"], asset_id, progress, require_words=True)
    asset = read_asset(project["id"], asset_id)
    cues = studio_captions.project_captions({**project, "captions": studio_captions.from_transcript(asset, transcript)})
    return {"srt": studio_captions.format_subtitles(cues, "srt"), "segments": transcript["segments"], "asset_id": asset_id}


def generate_captions(project_id: str, asset_id: str, progress) -> dict:
    asset = read_asset(project_id, asset_id)
    transcript = studio_transcript(project_id, asset_id, progress, require_words=True)
    return {"captions": studio_captions.from_transcript(asset, transcript)}


def transcript_path(project_id: str, asset_id: str) -> Path:
    return project_path(project_id) / "transcripts" / f"{asset_id}.json"


def read_transcript(project_id: str, asset_id: str) -> dict:
    read_asset(project_id, asset_id)
    return json.loads(transcript_path(project_id, asset_id).read_text(encoding="utf-8"))


def reopen_portable(upload) -> dict:
    """Read only the expected members of a project package, without extracting paths."""
    root = "AudioEnhancerMAX Project/"
    project_id = None
    success = False
    try:
        with zipfile.ZipFile(upload) as archive:
            index = archive.getinfo(root + "Project.json")
            if index.file_size > MAX_PORTABLE_MANIFEST_BYTES:
                raise ValueError("The project manifest exceeds 20 MB.")
            with archive.open(index) as stream:
                data = json.loads(stream.read(MAX_PORTABLE_MANIFEST_BYTES + 1))
            if not isinstance(data, dict) or data.get("schema_version") != 1:
                raise ValueError("This archive is not a supported Studio project.")
            document = StudioDocument.model_validate({key: data[key] for key in StudioDocument.model_fields if key in data})
            active = {clip.asset_id for clip in document.clips} | {cue.asset_id for cue in document.captions if cue.asset_id}
            sources = {item["id"]: item for item in data["assets"] if isinstance(item, dict)}
            if not active.issubset(sources) or len(sources) > 256:
                raise ValueError("The package media list differs from the timeline.")
            total = 0
            members = {}
            for identity, entry in sources.items():
                filename = str(entry["file"])
                digest = str(entry["sha256"])
                suffix = str(entry["suffix"])
                if (filename != f"Media/{identity}{suffix}" or suffix not in MEDIA_EXTENSIONS
                        or len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest)):
                    raise ValueError("The package contains an invalid source reference.")
                info = archive.getinfo(root + filename)
                if not 0 < info.file_size <= MAX_FILE_SIZE_MB * 1024 * 1024:
                    raise ValueError("A package source exceeds the import limit.")
                total += info.file_size
                if total > 4 * 1024 ** 3:
                    raise ValueError("The consolidated project exceeds 4 GB.")
                members[identity] = info
            created = create_project(document.name)
            project_id = created["id"]
            imported = {}
            imported_assets = []
            for identity, entry in sources.items():
                source = DialogueSource.model_validate(entry["dialogue"]) if "dialogue" in entry else None
                effect = EffectEvidence.model_validate(entry["sound_effect"]) if "sound_effect" in entry else None
                if source and effect:
                    raise ValueError("A source cannot be both a dialogue take and a generated sound effect.")
                if source:
                    source.take.origin = "project_package"
                if effect:
                    effect.origin = "project_package"
                with archive.open(members[identity]) as stream:
                    item = import_asset(project_id, Path(str(entry["name"])).stem + entry["suffix"], stream,
                                        dialogue_source=source, effect_source=effect)
                if item["sha256"] != entry["sha256"]:
                    raise ValueError("A source differs from the SHA-256 recorded in the project.")
                imported[identity] = item["id"]
                imported_assets.append(item)
            for clip in document.clips:
                clip.asset_id = imported[clip.asset_id]
                clip.dialogue_review = None
                clip.effect_review = None
            for cue in document.captions:
                if cue.asset_id:
                    cue.asset_id = imported[cue.asset_id]
            from app.services.studio_continuity import verify_portable_lineage
            from app.services.studio_dubbing import verify_portable_lineage as verify_dubbing_lineage
            verify_portable_lineage(project_id, imported_assets)
            verify_dubbing_lineage(imported_assets)
            restored = save_project(project_id, created["revision"], document, "Opened consolidated project",
                                    preserve_review_history=True)
            success = True
            return restored
    except (zipfile.BadZipFile, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("The file is not a readable Studio project package.") from exc
    finally:
        if project_id and not success:
            with DB_LOCK, closing(connect()) as database, database:
                database.execute("DELETE FROM revisions WHERE project=?", (project_id,))
                database.execute("DELETE FROM assets WHERE project=?", (project_id,))
                database.execute("DELETE FROM navigation WHERE project=?", (project_id,))
                database.execute("DELETE FROM identity_migrations WHERE project=?", (project_id,))
                database.execute("DELETE FROM file_events WHERE json_extract(document, '$.project_id')=?", (project_id,))
                database.execute("DELETE FROM projects WHERE id=?", (project_id,))
            shutil.rmtree(project_path(project_id), ignore_errors=True)
