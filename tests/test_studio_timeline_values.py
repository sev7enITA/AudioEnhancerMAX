"""Round-trip editing values through both Studio formats and verify the revision audit."""

from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json

from fastapi.testclient import TestClient
import numpy as np
import pytest
import soundfile as sf

from app.main import app
from app.services import project_studio as studio
from app.services.studio_timeline_values import CSV_COLUMNS, MAX_BYTES, VALUE_SCHEMA


def local_client():
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18859))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = local_client()
    draft = local.post("/api/studio/projects", json={"name": "Exchange fixture"}).json()
    url = f"/api/studio/projects/{draft['id']}"
    wave = BytesIO()
    sf.write(wave, np.zeros(studio.RATE * 4), studio.RATE, format="WAV")
    uploaded = local.post(f"{url}/assets", files={"file": ("Fixture audio.wav", wave.getvalue())})
    assert uploaded.status_code == 200, uploaded.text
    asset = uploaded.json()
    document = {
        "name": draft["name"],
        "tracks": [draft["tracks"][0], {"id": "second", "name": "Second"}],
        "clips": [{"id": "clip-a", "track_id": draft["tracks"][0]["id"], "asset_id": asset["id"],
                   "start": 0.125, "in_point": 0.25, "out_point": 2.25, "fade_in": 0.05, "gain_db": -1}],
        "markers": [{"time": 1.25, "label": "Check cue"}],
    }
    saved = local.put(url, json={"revision": 1, "label": "Created fixture", "document": document})
    assert saved.status_code == 200, saved.text
    return local, url, saved.json()


def export(local, url, revision, fmt):
    return local.get(f"{url}/timeline-values", params={"revision": revision, "format": fmt})


def exchange(local, url, revision, fmt, payload, fingerprint=None, **request):
    form = {"revision": revision, "format": fmt}
    if fingerprint is not None:
        form["preview_sha256"] = fingerprint
    return local.post(f"{url}/timeline-values", data=form,
                      files={"file": (f"test.{fmt}", payload)}, **request)


def audit(local, url, revision):
    response = local.get(f"{url}/timeline-values-audit", params={"revision": revision})
    assert response.status_code == 200, response.text
    return response.json()


def json_edit(project, revision, *rows):
    return json.dumps({"schema": VALUE_SCHEMA, "project_id": project, "base_revision": revision,
                       "values": [dict(zip(("entity", "id", "field", "value"), row)) for row in rows]}).encode()


def csv_edit(project, revision, *rows):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    writer.writerows((project, revision, *row[:3], json.dumps(row[3], ensure_ascii=False)) for row in rows)
    # Excel-style BOM and CRLF remain valid.
    return output.getvalue().encode("utf-8-sig")


def changes(report):
    return {(row["entity"], row["id"], row["field"]): (row["before"], row["after"])
            for row in report["changes"]}


def test_two_imports_have_field_audits_and_multilevel_undo_redo(setup):
    local, url, original = setup
    project, revision = original["id"], original["revision"]
    as_csv = export(local, url, revision, "csv")
    as_json = export(local, url, revision, "json")
    assert as_csv.status_code == as_json.status_code == 200
    assert as_csv.headers["content-disposition"].endswith('-r2.csv"')
    csv_rows = list(csv.DictReader(StringIO(as_csv.text, newline="")))
    first = [(row["entity"], row["id"], row["field"],
              json.loads(json.loads(row["value_json"])) if row["value_encoding"] else json.loads(row["value_json"]),
              json.loads(row["label_json"])) for row in csv_rows]
    last = [(row["entity"], row["id"], row["field"], row["value"], row["label"])
            for row in as_json.json()["values"]]
    assert first == last
    assert next(item[4] for item in last if item[:3] == ("clip", "clip-a", "start")) == "Fixture audio.wav"
    assert exchange(local, url, revision, "csv", as_csv.content).json()["changes"] == []
    assert exchange(local, url, revision, "json", as_json.content).json()["changes"] == []

    note = 'À revoir, "grain".\nDeuxième écoute.'
    csv_payload = csv_edit(project, revision,
                           ("clip", "clip-a", "start", 1.2345), ("clip", "clip-a", "track_id", "second"),
                           ("marker", "1", "note", note), ("project", "timeline", "bpm", 96))
    first_preview = exchange(local, url, revision, "csv", csv_payload).json()
    assert changes(first_preview) == {("clip", "clip-a", "start"): (0.125, 1.2345),
                                      ("clip", "clip-a", "track_id"): ("track-1", "second"),
                                      ("marker", "1", "note"): ("", note),
                                      ("project", "timeline", "bpm"): (None, 96)}
    assert not first_preview["applied"]
    assert local.get(url).json() == original
    assert exchange(local, url, revision, "csv", csv_payload + b"\r\n",
                    first_preview["review_sha256"]).status_code == 409
    assert local.get(url).json() == original

    first_apply = exchange(local, url, revision, "csv", csv_payload, first_preview["review_sha256"])
    assert first_apply.status_code == 200, first_apply.text
    assert first_apply.json()["revision"] == revision + 1
    assert first_apply.json()["timeline_values_evidence"]["applied"]
    first_audit = audit(local, url, revision + 1)
    assert changes(first_audit) == changes(first_preview)
    assert first_audit["source"]["file_sha256"] == sha256(csv_payload).hexdigest()
    assert first_audit["source"]["review_sha256"] == first_preview["review_sha256"]

    json_payload = json_edit(project, revision + 1,
                             ("clip", "clip-a", "out_point", 2),
                             ("clip", "clip-a", "gain_db", -3.5),
                             ("clip", "clip-a", "automation", [{"time": 0.75, "db": -6}]),
                             ("track", "second", "muted", True))
    next_preview = exchange(local, url, revision + 1, "json", json_payload).json()
    assert len(next_preview["changes"]) == 4
    next_apply = exchange(local, url, revision + 1, "json", json_payload, next_preview["review_sha256"])
    assert next_apply.status_code == 200, next_apply.text
    assert next_apply.json()["revision"] == revision + 2
    assert audit(local, url, revision + 2)["source"]["format"] == "json"
    assert exchange(local, url, revision + 2, "csv", csv_payload).status_code == 409

    def navigate(base, direction):
        response = local.post(f"{url}/navigate", json={"revision": base, "direction": direction})
        assert response.status_code == 200, response.text
        return response.json()

    undo_one = navigate(revision + 2, "undo")
    assert undo_one["clips"][0]["gain_db"] == -1 and undo_one["clips"][0]["start"] == 1.2345
    undo_two = navigate(revision + 3, "undo")
    assert undo_two["clips"] == original["clips"] and undo_two["markers"] == original["markers"]
    redo_one = navigate(revision + 4, "redo")
    assert redo_one["clips"][0]["start"] == 1.2345
    redo_two = navigate(revision + 5, "redo")
    assert redo_two["clips"] == next_apply.json()["clips"]
    undo_audit = audit(local_client(), url, revision + 3)
    assert changes(undo_audit)[("clip", "clip-a", "gain_db")] == (-3.5, -1)
    assert changes(audit(local_client(), url, revision + 6))[("clip", "clip-a", "gain_db")] == (-1, -3.5)
    summaries = local.get(f"{url}/timeline-values-audit").json()
    assert [entry["revision"] for entry in summaries["entries"]] == list(range(revision + 6, 1, -1))


def test_import_rejects_bad_metadata_types_fields_and_unauthorized_requests(setup):
    local, url, original = setup
    identity, revision = original["id"], original["revision"]
    checked = ("clip", "clip-a", "start", 1.125)
    for payload in [
        json_edit(identity, revision, checked, checked),
        json_edit(identity, revision, ("clip", "clip-a", "asset_id", "bogus")),
        json_edit(identity, revision, ("clip", "clip-a", "start", "1.25")),
        json_edit(identity, revision, ("clip", "clip-a", "start", True)),
        json_edit(identity, revision, ("clip", "clip-a", "out_point", 0.25)),
        json_edit(identity, revision, ("clip", "clip-a", "track_id", "missing")),
        json_edit(identity, revision, ("marker", "2", "time", 1.25)),
        json_edit(identity, revision, ("clip", "clip-a", "automation", [{"time": 3, "db": -7}])),
    ]:
        response = exchange(local, url, revision, "json", payload)
        assert response.status_code == 422, response.text

    good = json_edit(identity, revision, checked)
    assert exchange(local, url, revision, "json", json_edit("other", revision, checked)).status_code == 409
    assert exchange(local, url, revision, "json", good, headers={"Origin": "https://example.invalid"}).status_code == 403
    assert exchange(local, url, revision, "csv", b"entity;id;field\n").status_code == 422
    assert exchange(local, url, revision, "csv", b"").status_code == 413
    assert exchange(local, url, revision, "json", b"x" * (MAX_BYTES + 1)).status_code == 413
    assert local.get(url).json() == original


def test_repeated_apply_is_one_revision_and_audit_keeps_import_provenance(setup):
    local, url, original = setup
    revision = original["revision"]
    data = json_edit(original["id"], revision, ("clip", "clip-a", "start", 1.25))
    result = exchange(local, url, revision, "json", data).json()
    fingerprint = result["review_sha256"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        submissions = [pool.submit(exchange, local_client(), url, revision, "json", data, fingerprint) for _ in range(2)]
        assert sorted(job.result().status_code for job in submissions) == [200, 409]
    assert local.get(url).json()["revision"] == revision + 1
    assert audit(local, url, revision + 1)["source"]["review_sha256"] == fingerprint


def test_field_audit_outlives_the_recent_edit_window_and_pages_by_revision(setup):
    local, url, original = setup
    project, first = original["id"], original["revision"]
    document = studio.StudioDocument.model_validate({key: original[key] for key in studio.StudioDocument.model_fields})
    latest = first + studio.MAX_HISTORY + 2
    for revision in range(first + 1, latest + 1):
        document.bpm = 90 + revision % 2
        studio.save_project(project, revision - 1, document, "Adjusted beat grid")

    assert local.get(url).json()["revision"] == latest
    with pytest.raises(FileNotFoundError):
        studio.get_project(project, first)
    assert ("clip", "clip-a", "start") in changes(audit(local_client(), url, first))
    pages, cursor = [], latest + 1
    while cursor is not None:
        result = local.get(f"{url}/timeline-values-audit", params={"before_revision": cursor}).json()
        pages.extend(item["revision"] for item in result["entries"])
        cursor = result["next_before_revision"]
    assert pages == list(range(latest, first - 1, -1))


def recover(local, url, revision, payload, resolutions=None, fingerprint=None, fmt="json"):
    form = {"revision": revision, "format": fmt}
    if resolutions is not None:
        form["resolutions"] = json.dumps(resolutions)
    if fingerprint is not None:
        form["preview_sha256"] = fingerprint
    return local.post(f"{url}/timeline-values-recovery", data=form,
                      files={"file": (f"recovery.{fmt}", payload)})


def edited_document(project):
    return {key: project[key] for key in studio.StudioDocument.model_fields}


def test_spreadsheet_protected_csv_preserves_precision_and_rejects_lost_quotes(setup):
    local, url, project = setup
    contents = export(local, url, project["revision"], "csv").text
    rows = list(csv.DictReader(StringIO(contents, newline="")))
    mark = next(row for row in rows if row["field"] == "in_point")
    assert mark["value_json"] == '"0.25"' and mark["value_encoding"] == "decimal-text"
    bpm = next(row for row in rows if row["field"] == "bpm")
    bpm["value_json"] = "101"
    for row in rows:
        if row["value_json"] in ("true", "false"):
            row["value_json"] = row["value_json"].upper()

    def sheet():
        buffer = StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=rows[0].keys(), delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue().encode("utf-8-sig")

    outcome = exchange(local, url, project["revision"], "csv", sheet())
    assert outcome.status_code == 200 and changes(outcome.json()) == {("project", "timeline", "bpm"): (None, 101)}
    mark["value_json"] = "250"
    error = exchange(local, url, project["revision"], "csv", sheet())
    assert error.status_code == 422 and "keep a decimal in quotes" in error.json()["detail"]
    assert local.get(url).json() == project


def test_recovery_merges_independent_edits_and_requires_explicit_conflict_choices(setup):
    local, url, original = setup
    document = edited_document(original)
    # Diverge on gain while retaining a current marker note.
    document["clips"][0]["gain_db"] = -2
    document["markers"][0]["note"] = "Retain the current note"
    head = local.put(url, json={"revision": 2, "label": "Changed in Studio", "document": document}).json()
    payload = json_edit(original["id"], 2,
                        ("clip", "clip-a", "start", 1.2345), ("clip", "clip-a", "gain_db", -3.25),
                        ("marker", "1", "note", "External note"), ("clip", "clip-a", "fade_in", 0.05))

    first = recover(local, url, 3, payload).json()
    assert not first["ready"] and {row["reason"] for row in first["conflicts"]} == {"both-changed", "marker-review"}
    assert changes(first) == {("clip", "clip-a", "start"): (0.125, 1.2345)}
    assert local.get(url).json() == head
    assert recover(local, url, 3, payload, fingerprint=first["review_sha256"]).status_code == 422

    choices = {"clip:clip-a:gain_db": "file", "marker:1:note": "current"}
    checked = recover(local, url, 3, payload, choices).json()
    assert checked["ready"] and checked["base_revision"] == 2 and checked["current_revision"] == 3
    assert recover(local, url, 3, payload, choices | {"clip:clip-a:gain_db": "current"},
                   checked["review_sha256"]).status_code == 409
    assert recover(local, url, 3, payload, choices, first["review_sha256"]).status_code == 409
    applied = recover(local, url, 3, payload, choices, checked["review_sha256"])
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["revision"] == 4 and result["clips"][0]["gain_db"] == -3.25
    assert result["markers"][0]["note"] == "Retain the current note"
    evidence = audit(local, url, 4)
    assert changes(evidence) == changes(checked)
    assert evidence["source"]["original_base_revision"] == 2
    assert ["file", "current"] == [row["choice"] for row in evidence["source"]["decisions"] if row["reason"]]
    undo = local.post(f"{url}/navigate", json={"revision": 4, "direction": "undo"}).json()
    assert undo["clips"] == head["clips"] and undo["markers"] == head["markers"]
    redo = local.post(f"{url}/navigate", json={"revision": 5, "direction": "redo"}).json()
    assert redo["clips"] == result["clips"]
    assert changes(audit(local, url, 5))[("clip", "clip-a", "gain_db")] == (-3.25, -2)


def test_recovery_flags_coupled_errors_and_uncertain_markers(setup):
    local, url, original = setup
    document = edited_document(original)
    document["clips"][0]["fade_in"] = 1.8
    document["markers"][0]["time"] = 1.5
    head = local.put(url, json={"revision": 2, "label": "Changed fade and marker", "document": document}).json()
    payload = json_edit(original["id"], 2, ("clip", "clip-a", "out_point", 1.25),
                        ("clip", "clip-a", "gain_db", -4), ("marker", "1", "note", "Check breath"))
    first = recover(local, url, 3, payload).json()
    assert first["validation_error"] == "A clip goes outside its media, track or project limits."
    assert first["conflicts"][0]["reason"] == "marker-identity" and not first["conflicts"][0]["can_use_file"]
    assert recover(local, url, 3, payload, {"marker:1:note": "file"}).status_code == 422
    choices = {"clip:clip-a:out_point": "current", "marker:1:note": "current"}
    ready = recover(local, url, 3, payload, choices).json()
    assert ready["ready"] and not ready["validation_error"]
    assert changes(ready) == {("clip", "clip-a", "gain_db"): (-1, -4)}
    document["bpm"] = 95
    local.put(url, json={"revision": 3, "label": "Another edit", "document": document}).raise_for_status()
    assert recover(local, url, 3, payload, choices, ready["review_sha256"]).status_code == 409
    assert recover(local, url, 4, payload, choices, ready["review_sha256"]).status_code == 409
    assert head["clips"][0]["fade_in"] == local.get(url).json()["clips"][0]["fade_in"]


def test_recovery_has_actionable_response_when_base_was_pruned(setup):
    local, url, project = setup
    document = edited_document(project)
    document["bpm"] = 92
    studio.save_project(project["id"], 2, studio.StudioDocument.model_validate(document), "Updated BPM")
    with studio.edit_database() as (db, _):
        db.execute("DELETE FROM revisions WHERE project=? AND revision=2", (project["id"],))
    data = json_edit(project["id"], 2, ("project", "timeline", "bpm", 96))
    response = recover(local, url, 3, data)
    assert response.status_code == 410 and "Export the current timeline" in response.json()["detail"]


def test_confirmed_region_parses_csv_decimals_and_binds_display_date_to_review(setup):
    local, url, project = setup

    def protected(value, revision):
        buffer = StringIO(newline="")
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow((*CSV_COLUMNS, "label_json", "value_encoding"))
        writer.writerow((project["id"], revision, "clip", "clip-a", "start", json.dumps(value), "clip", "decimal-text"))
        return buffer.getvalue().encode()

    def compare(data, region, order, fingerprint=None, recovery=False):
        head = 3 if recovery else 2
        fields = {"revision": head, "format": "csv", "csv_region": region, "date_order": order}
        if fingerprint:
            fields["preview_sha256"] = fingerprint
        if recovery:
            fields["resolutions"] = '{"clip:clip-a:start":"file"}'
        route = "/timeline-values-recovery" if recovery else "/timeline-values"
        return local.post(url + route, data=fields, files={"file": ("dated.csv", data)})

    file = protected("1,2345", 2)
    assert compare(file, "en-US", "mdy").status_code == 422
    preview = compare(file, "it-IT", "ymd")
    assert preview.status_code == 200, preview.text
    report = preview.json()
    assert report["csv_region"] == "it-IT" and report["date_order"] == "ymd" and report["decimal_separator"] == ","
    assert changes(report)[("clip", "clip-a", "start")] == (0.125, 1.2345)
    assert compare(file, "it-IT", "dmy", report["review_sha256"]).status_code == 409
    assert compare(file, "it-IT", "ymd", report["review_sha256"]).status_code == 200
    audit_record = audit(local, url, 3)
    assert audit_record["source"]["date_order"] == "ymd"
    assert audit_record["time"].endswith("+00:00") and "T" in audit_record["time"]

    recovery_file = protected("2,125", 2)
    resolved = compare(recovery_file, "de-DE", "mdy", recovery=True).json()
    assert resolved["ready"] and resolved["csv_region"] == "de-DE" and resolved["date_order"] == "mdy"
    assert compare(recovery_file, "de-DE", "mdy", resolved["review_sha256"], recovery=True).status_code == 200
    recovered = audit(local, url, 4)
    assert recovered["source"]["date_order"] == "mdy"
    assert changes(recovered)[("clip", "clip-a", "start")] == (1.2345, 2.125)
