"""Portable field values and a local before/after record of saved Studio edits."""

from contextlib import closing
import csv
from hashlib import sha256
from io import StringIO
import json
import re
from typing import Literal

from pydantic import ValidationError

from app.services import project_studio as studio, studio_captions, studio_file_identity

Format = Literal["csv", "json"]
CSVRegion = Literal["en-US", "en-GB", "it-IT", "de-DE", "fr-FR", "es-ES", "en-CA", "ja-JP"]
DateOrder = Literal["dmy", "mdy", "ymd"]
CSV_DATE_ORDERS = {
    "en-US": "mdy", "en-GB": "dmy", "it-IT": "dmy", "de-DE": "dmy",
    "fr-FR": "dmy", "es-ES": "dmy", "en-CA": "ymd", "ja-JP": "ymd",
}
DECIMAL_COMMA_REGIONS = {"it-IT", "de-DE", "fr-FR", "es-ES"}
COMMA_DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]*),[0-9]+(?:[eE][+-]?[0-9]+)?")
MAX_MIB = 12
MAX_BYTES = MAX_MIB * 1024**2
VALUE_SCHEMA = "audioenhancermax.studio-timeline-values/v1"
PREVIEW_SCHEMA = "audioenhancermax.studio-timeline-values-preview/v1"
RECOVERY_SCHEMA = "audioenhancermax.studio-timeline-values-recovery/v1"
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
CSV_LABEL_COLUMNS = (*CSV_COLUMNS, "label_json")
CSV_SPREADSHEET_COLUMNS = (*CSV_LABEL_COLUMNS, "value_encoding")
CSV_HEADERS = (CSV_COLUMNS, CSV_LABEL_COLUMNS, CSV_SPREADSHEET_COLUMNS)
CSV_BOOLEAN_FIELDS = {("track", "muted"), ("clip", "effects_bypass")}
CSV_NUMERIC_FIELDS = {
    "project": ("bpm",),
    "clip": tuple(field for field in EDITABLE["clip"] if field not in {"track_id", "effects_bypass", "automation"}),
    "marker": ("time",),
}


class RecoveryBaseUnavailable(ValueError):
    pass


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
    writer.writerow(CSV_SPREADSHEET_COLUMNS)
    for row in values:
        # Keep text values as JSON literals, including their quotes in spreadsheet cells.
        raw = row["value"]
        protected = isinstance(raw, float) and not raw.is_integer()
        value = json.dumps(str(raw) if protected else raw, ensure_ascii=False,
                           separators=(",", ":"), allow_nan=False)
        writer.writerow((metadata["project_id"], metadata["base_revision"], row["entity"], row["id"],
                         row["field"], value, json.dumps(row["label"], ensure_ascii=False),
                         "decimal-text" if protected else ""))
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


def import_conventions(fmt: Format, region: CSVRegion, date_order: DateOrder | None) -> dict:
    if fmt == "json":
        return {}
    return {"csv_region": region, "date_order": date_order or CSV_DATE_ORDERS[region],
            "decimal_separator": "," if region in DECIMAL_COMMA_REGIONS else "."}


def normalize_csv_decimal(literal: str, region: CSVRegion) -> str:
    if region in DECIMAL_COMMA_REGIONS and COMMA_DECIMAL.fullmatch(literal):
        return literal.replace(",", ".")
    return literal


def read_csv(text: str, region: CSVRegion) -> tuple[str | None, int | None, list]:
    stream = StringIO(text, newline="")
    delimiter = ";" if ";" in stream.readline() else ","
    stream.seek(0)
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    header = tuple(next(reader, ()))
    if header not in CSV_HEADERS:
        raise ValueError("Keep the Studio CSV headers. Use UTF-8 with commas or semicolons.")
    rows = []
    binding = None
    for row in reader:
        if not row:
            continue
        line = reader.line_num
        if len(row) != len(header) or not row[1].isascii() or not row[1].isdigit() or len(row[1]) > 16:
            raise ValueError(f"Invalid columns or revision in CSV row {line}.")
        declared = (row[0], int(row[1]))
        if binding is not None and declared != binding:
            raise ValueError(f"All CSV rows must use the same project and base revision. Check row {line}.")
        binding = declared
        entity, identity, field, literal = row[2:6]
        # Excel and Numbers serialize boolean cells with uppercase TRUE/FALSE.
        if (entity, field) in CSV_BOOLEAN_FIELDS and literal.strip() in {"TRUE", "FALSE"}:
            literal = literal.strip().lower()
        encoding = row[7] if header == CSV_SPREADSHEET_COLUMNS else ""
        if encoding not in ("", "decimal-text"):
            raise ValueError(f"CSV row {line}: keep the exported value_encoding.")
        try:
            if field in CSV_NUMERIC_FIELDS.get(entity, ()) and encoding != "decimal-text":
                literal = normalize_csv_decimal(literal.strip(), region)
            value = read_json(literal)
        except (ValueError, RecursionError) as error:
            raise ValueError(f"CSV row {line}, value_json: check the value and selected CSV region.") from error
        if encoding == "decimal-text":
            try:
                number = read_json(normalize_csv_decimal(value.strip(), region)) if isinstance(value, str) else None
            except (ValueError, RecursionError) as error:
                raise ValueError(f'CSV row {line}: keep a decimal in quotes, such as "0.125".') from error
            if type(number) not in (int, float):
                raise ValueError(f'CSV row {line}: keep a decimal in quotes, such as "0.125".')
            value = number
        rows.append({"entity": entity, "id": identity, "field": field, "value": value})
        if len(rows) > MAX_ROWS:
            break
    identity, revision = binding or (None, None)
    return identity, revision, rows


def parse_values(fmt: Format, payload: bytes, region: CSVRegion) -> tuple[str, int, list]:
    if not 0 < len(payload) <= MAX_BYTES:
        raise ValueError(f"Choose a timeline values file up to {MAX_MIB} MiB.")
    try:
        text = payload.decode("utf-8-sig")
        if fmt == "json":
            sheet = read_json(text)
            if (not isinstance(sheet, dict) or set(sheet) != {"schema", "project_id", "base_revision", "values"}
                    or sheet["schema"] != VALUE_SCHEMA or type(sheet["base_revision"]) is not int
                    or not isinstance(sheet["project_id"], str) or not isinstance(sheet["values"], list)):
                raise ValueError("Use the Studio timeline values JSON format.")
            identity, revision, rows = sheet["project_id"], sheet["base_revision"], sheet["values"]
        else:
            identity, revision, rows = read_csv(text, region)
    except (UnicodeError, RecursionError, csv.Error, json.JSONDecodeError) as error:
        raise ValueError("Read the file as UTF-8 and check the CSV or JSON values.") from error
    if not 0 < len(rows) <= MAX_ROWS:
        raise ValueError(f"Use between 1 and {MAX_ROWS} value rows.")
    if not identity or revision < 1:
        raise ValueError("Use a valid project ID and saved base revision.")
    return identity, revision, rows


def document_for(project: dict) -> studio.StudioDocument:
    return studio.StudioDocument.model_validate({key: project[key] for key in studio.StudioDocument.model_fields})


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


def apply_rows(original: studio.StudioDocument, rows: list) -> studio.StudioDocument:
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
    return document


def validate_candidate(document: studio.StudioDocument, assets: list):
    studio.validate_timeline(document, assets)
    # Fail during preview if the result could not be saved.
    if len(document.model_dump_json().encode("utf-8")) > studio_captions.MAX_CAPTION_BYTES:
        raise ValueError("The Studio project document exceeds 4 MB.")
    studio_captions.project_captions(document.model_dump())


def preview(project: dict, fmt: Format, payload: bytes, region: CSVRegion = "en-US",
            date_order: DateOrder | None = None) -> tuple[dict, studio.StudioDocument]:
    identity, base_revision, rows = parse_values(fmt, payload, region)
    if identity != project["id"]:
        raise studio.StaleStudioProject("This file belongs to a different Studio project.")
    if base_revision != project["revision"]:
        raise studio.StaleStudioProject("The file is from a different revision. Use Recover outdated file for an older revision.")
    original = document_for(project)
    document = apply_rows(original, rows)
    validate_candidate(document, project["assets"])
    report = {
        "schema": PREVIEW_SCHEMA, "project_id": project["id"], "base_revision": project["revision"],
        "format": fmt, "file_sha256": sha256(payload).hexdigest(),
        **import_conventions(fmt, region, date_order),
        "changes": differences(original, document), "applied": False,
    }
    report["review_sha256"] = sha256(studio_file_identity.canonical(report)).hexdigest()
    return report, document


def recovery_choices(raw: str | None) -> dict:
    if raw is None:
        return {}
    if len(raw) > MAX_ROWS * 180:
        raise ValueError("Too many recovery choices.")
    try:
        choices = read_json(raw)
    except (RecursionError, json.JSONDecodeError) as error:
        raise ValueError("Invalid timeline recovery choices.") from error
    if not isinstance(choices, dict) or any(choice not in ("file", "current") for choice in choices.values()):
        raise ValueError("Choose Use file or Keep current for each reviewed field.")
    return choices


def marker_slots(before: list, current: list) -> dict[str, str]:
    """When markers have changed, a unique exact time/label match still needs explicit review."""
    if before == current:
        return {str(index): str(index) for index in range(1, len(before) + 1)}
    def anchors(markers):
        result = {}
        for index, marker in enumerate(markers, 1):
            result.setdefault((marker.time, marker.label), []).append(str(index))
        return result

    base_anchors, current_anchors = anchors(before), anchors(current)
    return {slots[0]: current_anchors[key][0] for key, slots in base_anchors.items()
            if len(slots) == 1 and len(current_anchors.get(key, ())) == 1}


def recovery_review(project: dict, fmt: Format, payload: bytes, raw_choices: str | None, region: CSVRegion = "en-US",
                    date_order: DateOrder | None = None) -> tuple[dict, studio.StudioDocument]:
    identity, base_revision, rows = parse_values(fmt, payload, region)
    if identity != project["id"]:
        raise studio.StaleStudioProject("This file belongs to a different Studio project.")
    if base_revision >= project["revision"]:
        raise ValueError("Recovery requires an older saved revision. Use Preview changes for a current file.")
    try:
        base = document_for(studio.get_project(identity, base_revision))
    except FileNotFoundError as error:
        raise RecoveryBaseUnavailable(
            "Studio no longer has the file’s base revision. Export the current timeline and copy the intended edits into it."
        ) from error

    current = document_for(project)
    incoming = apply_rows(base, rows)
    choices = recovery_choices(raw_choices)
    targets = sections(current.model_dump(include=TIMELINE_FIELDS))
    base_assets = {clip.id: clip.asset_id for clip in base.clips}
    slots = marker_slots(base.markers, current.markers)
    markers_changed = base.markers != current.markers
    edits, proposals, conflicts = [], [], []
    recognized = set()

    for change in differences(base, incoming):
        entity, member, field = (change[key] for key in ("entity", "id", "field"))
        key = f"{entity}:{member}:{field}"
        base_value, incoming_value = change["before"], change["after"]
        target_id = slots.get(member) if entity == "marker" else member
        actual = targets[entity].get(target_id)
        current_value = actual[field] if actual is not None else None
        reason = None
        can_use_file = True
        if actual is None:
            reason = "marker-identity" if entity == "marker" else "removed"
            can_use_file = False
        elif entity == "clip" and actual["asset_id"] != base_assets[member]:
            reason, can_use_file = "source-changed", False
        elif entity == "clip" and field == "track_id" and incoming_value not in targets["track"]:
            reason, can_use_file = "target-track-missing", False
        elif current_value == incoming_value:
            continue
        elif entity == "marker" and markers_changed:
            reason = "marker-review"
        elif current_value != base_value:
            reason = "both-changed"

        recognized.add(key)
        choice = choices.get(key, "file" if reason is None else None)
        if choice == "file" and not can_use_file:
            raise ValueError("This field can only keep the current project value.")
        item = {"key": key, "entity": entity, "id": member, "field": field, "base": base_value,
                "current": current_value, "incoming": incoming_value, "can_use_file": can_use_file,
                "reason": reason, "choice": choice}
        if reason is None:
            proposals.append(item)
        else:
            conflicts.append(item)
        if choice == "file":
            edits.append({"entity": entity, "id": target_id, "field": field, "value": incoming_value})

    if choices.keys() - recognized:
        raise ValueError("A recovery choice does not match the reviewed file. Preview it again.")
    candidate = apply_rows(current, edits)
    validation_error = None
    try:
        validate_candidate(candidate, project["assets"])
    except ValueError as error:
        validation_error = str(error)

    changes = differences(current, candidate)
    report = {
        "schema": RECOVERY_SCHEMA, "project_id": identity, "base_revision": base_revision,
        "current_revision": project["revision"], "format": fmt, "file_sha256": sha256(payload).hexdigest(),
        **import_conventions(fmt, region, date_order),
        "proposals": proposals, "conflicts": conflicts, "changes": changes, "validation_error": validation_error,
        "ready": bool(changes) and not validation_error and all(item["choice"] is not None for item in conflicts),
        "applied": False,
    }
    report["review_sha256"] = sha256(studio_file_identity.canonical(report)).hexdigest()
    return report, candidate


def audit_source(evidence: dict) -> dict:
    fields = ("format", "file_sha256", "review_sha256", "csv_region", "date_order", "decimal_separator")
    return {key: evidence[key] for key in fields if key in evidence}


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
