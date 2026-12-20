"""Portable field values and a local before/after record of saved Studio edits."""

from contextlib import closing
import csv
from hashlib import sha256
from io import StringIO
import json
from typing import Literal

from pydantic import ValidationError

from app.services import project_studio as studio, studio_captions, studio_file_identity

Format = Literal["csv", "json"]
MAX_MIB = 12
MAX_BYTES = MAX_MIB * 1024**2
VALUE_SCHEMA = "audioenhancermax.studio-timeline-values/v1"
PREVIEW_SCHEMA = "audioenhancermax.studio-timeline-values-preview/v1"
AUDIT_SCHEMA = "audioenhancermax.studio-timeline-values-audit/v1"
CSV_COLUMNS = ("project_id", "base_revision", "entity", "id", "field", "value_json")
EDITABLE = {
    "project": ("bpm",),
    "track": ("name", "muted"),
    "clip": ("track_id", "start", "in_point", "out_point", "fade_in", "fade_out", "gain_db",
             "clarity", "warmth", "echo", "eq_hz", "ratio", "threshold_db", "effects_bypass", "automation"),
    "marker": ("time", "label", "note"),
}
MAX_ROWS = 1 + 32 * len(EDITABLE["track"]) + 256 * len(EDITABLE["clip"]) + 128 * len(EDITABLE["marker"])
PAGE_SIZE = 25
TIMELINE_FIELDS = {"bpm", "tracks", "clips", "markers"}


def sections(document: dict) -> dict:
    """Map editing objects to the identifiers written in an exchange file."""
    for marker in document["markers"]:
        marker.setdefault("note", "")
    return {
        "project": {"timeline": document},
        "track": {track["id"]: track for track in document["tracks"]},
        "clip": {clip["id"]: clip for clip in document["clips"]},
        "marker": {str(index): marker for index, marker in enumerate(document["markers"], 1)},
    }


def export_values(project: dict, fmt: Format) -> bytes:
    document = studio.StudioDocument.model_validate({key: project[key] for key in studio.StudioDocument.model_fields})
    groups = sections(document.model_dump(include=TIMELINE_FIELDS))
    asset_names = {asset["id"]: asset["name"] for asset in project["assets"]}
    names = {
        "project": {"timeline": document.name},
        "track": {identity: track["name"] for identity, track in groups["track"].items()},
        "clip": {identity: asset_names.get(clip["asset_id"], "Audio clip") for identity, clip in groups["clip"].items()},
        "marker": {identity: marker["label"] for identity, marker in groups["marker"].items()},
    }
    values = [
        {"entity": entity, "id": identity, "field": field, "value": item[field], "label": names[entity][identity]}
        for entity, group in groups.items()
        for identity, item in group.items()
        for field in EDITABLE[entity]
    ]
    metadata = {"project_id": project["id"], "base_revision": project["revision"]}
    if fmt == "json":
        return (json.dumps({"schema": VALUE_SCHEMA, **metadata, "values": values}, indent=2, ensure_ascii=False) + "\n").encode()
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow((*CSV_COLUMNS, "label_json"))
    for row in values:
        # Keep text values as JSON literals, including their quotes in spreadsheet cells.
        value = json.dumps(row["value"], ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        writer.writerow((metadata["project_id"], metadata["base_revision"], row["entity"], row["id"],
                         row["field"], value, json.dumps(row["label"], ensure_ascii=False)))
    return output.getvalue().encode()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key[:80]}.")
        result[key] = value
    return result


def read_json(text: str):
    def invalid_number(_literal):
        raise ValueError("Timeline values must use finite numbers.")

    return json.loads(text, object_pairs_hook=unique_object, parse_constant=invalid_number)


def check_origin(project: dict, identity: str, revision: int):
    if identity != project["id"] or revision != project["revision"]:
        raise studio.StaleStudioProject("Use values exported from this project and its current saved revision.")


def read_values(project: dict, fmt: Format, payload: bytes) -> list:
    if not 0 < len(payload) <= MAX_BYTES:
        raise ValueError(f"Choose a timeline values file up to {MAX_MIB} MiB.")
    try:
        text = payload.decode("utf-8-sig")
        if fmt == "json":
            sheet = read_json(text)
            if (not isinstance(sheet, dict) or set(sheet) != {"schema", "project_id", "base_revision", "values"}
                    or sheet["schema"] != VALUE_SCHEMA or type(sheet["base_revision"]) is not int
                    or not isinstance(sheet["values"], list)):
                raise ValueError("Use the Studio timeline values JSON format.")
            check_origin(project, sheet["project_id"], sheet["base_revision"])
            rows = sheet["values"]
        else:
            reader = csv.reader(StringIO(text, newline=""), strict=True)
            header = tuple(next(reader, ()))
            if header not in (CSV_COLUMNS, (*CSV_COLUMNS, "label_json")):
                raise ValueError("Keep the Studio CSV headers. Use a comma as the separator and UTF-8 encoding.")
            rows = []
            for line, row in enumerate(reader, 2):
                if not row:
                    continue
                if len(row) != len(header) or not row[1].isascii() or not row[1].isdigit() or len(row[1]) > 16:
                    raise ValueError(f"Invalid columns or revision in CSV row {line}.")
                check_origin(project, row[0], int(row[1]))
                rows.append(dict(zip(("entity", "id", "field", "value"), (*row[2:5], read_json(row[5])))))
                if len(rows) > MAX_ROWS:
                    break
    except (UnicodeError, RecursionError, csv.Error, json.JSONDecodeError) as error:
        raise ValueError("Read the file as UTF-8 and check the CSV or JSON values.") from error
    if not 0 < len(rows) <= MAX_ROWS:
        raise ValueError(f"Use between 1 and {MAX_ROWS} value rows.")
    return rows


def differences(before: studio.StudioDocument, after: studio.StudioDocument) -> list[dict]:
    first = sections(before.model_dump(include=TIMELINE_FIELDS))
    last = sections(after.model_dump(include=TIMELINE_FIELDS))
    result = []
    for entity, old_group in first.items():
        new_group = last[entity]
        fields = (*EDITABLE[entity], "asset_id") if entity == "clip" else EDITABLE[entity]
        for identity in dict.fromkeys((*old_group, *new_group)):
            old = old_group.get(identity)
            new = new_group.get(identity)
            operation = "added" if old is None else "removed" if new is None else "changed"
            for field in fields:
                previous = old[field] if old is not None else None
                current = new[field] if new is not None else None
                if operation != "changed" or previous != current:
                    result.append({"entity": entity, "id": identity, "field": field, "before": previous,
                                   "after": current, "operation": operation})
    return result


def preview(project: dict, fmt: Format, payload: bytes) -> tuple[dict, studio.StudioDocument]:
    rows = read_values(project, fmt, payload)
    original = studio.StudioDocument.model_validate({key: project[key] for key in studio.StudioDocument.model_fields})
    candidate = original.model_dump()
    targets = sections(candidate)
    seen = set()
    for row_number, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or set(row) - {"label"} != {"entity", "id", "field", "value"}
                or any(not isinstance(row[key], str) for key in ("entity", "id", "field"))
                or ("label" in row and not isinstance(row["label"], str))):
            raise ValueError(f"Invalid timeline values entry {row_number}.")
        entity, identity, field = row["entity"], row["id"], row["field"]
        key = (entity, identity, field)
        if entity not in EDITABLE or identity not in targets[entity] or field not in EDITABLE[entity]:
            raise ValueError(f"Entry {row_number} must name an existing editable Studio field.")
        if key in seen:
            raise ValueError(f"Another row already edits the field in entry {row_number}.")
        seen.add(key)
        targets[entity][identity][field] = row["value"]
    try:
        document = studio.StudioDocument.model_validate(candidate, strict=True)
    except ValidationError as error:
        issue = error.errors(include_url=False, include_context=False, include_input=False)[0]
        field = ".".join(map(str, issue["loc"]))
        raise ValueError(f"{field}: {issue['msg']}") from error
    studio.validate_timeline(document, project["assets"])
    # Fail during preview if the result could not be saved.
    if len(document.model_dump_json().encode("utf-8")) > studio_captions.MAX_CAPTION_BYTES:
        raise ValueError("The Studio project document exceeds 4 MB.")
    studio_captions.project_captions(document.model_dump())
    report = {
        "schema": PREVIEW_SCHEMA, "project_id": project["id"], "base_revision": project["revision"],
        "format": fmt, "file_sha256": sha256(payload).hexdigest(),
        "changes": differences(original, document), "applied": False,
    }
    report["review_sha256"] = sha256(studio_file_identity.canonical(report)).hexdigest()
    return report, document


def store_audit(db, before, after, project_id, revision, label, stamp, source=None):
    changes = differences(before, after)
    if not changes:
        return
    entry = {
        "schema": AUDIT_SCHEMA, "project_id": project_id, "base_revision": revision - 1, "revision": revision,
        "action": label, "time": stamp, "changes": changes,
    }
    if source is not None:
        entry["source"] = source
    db.execute("INSERT INTO timeline_value_audit VALUES (?, ?, ?, ?, ?, ?)",
               (project_id, revision, label, stamp, len(changes),
                json.dumps(entry, ensure_ascii=False, separators=(",", ":"))))


def read_audit(project_id: str, revision: int | None, before_revision: int | None) -> dict:
    with closing(studio.connect()) as db:
        head = db.execute("SELECT revision FROM projects WHERE id=?", (project_id,)).fetchone()
        if head is None:
            raise FileNotFoundError("Project not found.")
        if revision is not None:
            row = db.execute("SELECT document FROM timeline_value_audit WHERE project=? AND revision=?",
                             (project_id, revision)).fetchone()
            if row is None:
                raise FileNotFoundError("No timeline field audit was recorded for this revision.")
            return json.loads(row["document"])
        rows = db.execute(
            "SELECT revision, action, time, change_count FROM timeline_value_audit WHERE project=? AND revision<? "
            "ORDER BY revision DESC LIMIT ?", (project_id, before_revision or head["revision"] + 1, PAGE_SIZE + 1)
        ).fetchall()
    entries = [dict(row) | {"base_revision": row["revision"] - 1} for row in rows[:PAGE_SIZE]]
    return {"project_id": project_id, "entries": entries,
            "next_before_revision": entries[-1]["revision"] if len(rows) > PAGE_SIZE else None}
