import hashlib
import io
import json
import time
import zipfile

from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
import numpy as np
import pytest
import soundfile as sf

from app.main import app
from app.services import project_studio as studio
from app.services import studio_file_identity as identity
from app.services import studio_approvals


def source_bytes():
    buffer = io.BytesIO()
    phase = np.arange(studio.RATE)
    samples = (np.sin(2 * np.pi * 220 * phase / studio.RATE) * 0.15).astype(np.float32)
    sf.write(buffer, samples, studio.RATE, format="WAV", subtype="PCM_24")
    return buffer.getvalue()


def template(project, asset):
    doc = {field: project[field] for field in studio.StudioDocument.model_fields}
    doc["clips"] = [
        {"id": "clip-one", "asset_id": asset["id"], "track_id": "track-1", "start": 0, "out_point": 0.7,
         "fade_in": 0.05, "automation": [{"time": 0, "db": -4}, {"time": 0.7, "db": 0}]},
        {"id": "clip-two", "asset_id": asset["id"], "track_id": "track-1", "start": 0.5, "in_point": 0.1,
         "out_point": 0.8, "clarity": 10, "warmth": 15, "echo": 10},
    ]
    return doc


def complete(client, url, revision, kind):
    started = client.post(url + "/jobs", json={"revision": revision, "kind": kind})
    assert started.status_code == 202, started.text
    identity = started.json()["id"]
    for _ in range(100):
        current = client.get(f"{url}/jobs/{identity}").json()
        if current["status"] != "running":
            assert current["status"] == "complete", current
            return current["result"]
        time.sleep(0.02)
    raise AssertionError("Studio job did not complete")


def test_studio_revision_render_pack_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    projects = "/api/studio/projects"
    assert client.get(projects, headers={"Origin": "https://example.org"}).status_code == 403
    project = client.post(projects, json={"name": "Podcast clips"}).json()
    url = f"{projects}/{project['id']}"
    original = source_bytes()
    asset = client.post(url + "/assets", files={"file": ("clip.wav", original)}).json()
    document = template(project, asset)
    saved = client.put(url, json={"revision": 1, "label": "Trim and overlap", "document": document})
    assert saved.status_code == 200, saved.text
    revision = saved.json()["revision"]
    assert revision == 2
    assert client.put(url, json={"revision": 1, "label": "Stale edit", "document": document}).status_code == 409
    assert client.get(url).json()["clips"][1]["start"] == 0.5

    result = complete(client, url, revision, "render")
    output = client.get(result["url"]).content
    proof = client.get(result["report_url"]).json()
    assert proof["output_sha256"] == hashlib.sha256(output).hexdigest()
    assert proof["source_sha256"][asset["id"]] == hashlib.sha256(original).hexdigest()
    pcm, rate = sf.read(io.BytesIO(output))
    assert (len(pcm), rate) == (57600, 48000)
    assert np.max(np.abs(pcm[:400])) < np.max(np.abs(pcm[3500:7000]))
    assert studio.crossfades(saved.json()["clips"]) == {"clip-one": [(0.5, 0.7, False)], "clip-two": [(0.5, 0.7, True)]}
    assert client.get(f"{url}/assets/{asset['id']}/media?original=true").content == original

    package = client.get(complete(client, url, revision, "consolidate")["url"]).content
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        root = "AudioEnhancerMAX Project/"
        manifest = json.loads(archive.read(root + "Project.json"))
        assert archive.read(root + manifest["assets"][0]["file"]) == original
    reopened = client.post(projects + "/from-package", files={"file": ("session.zip", package)})
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["id"] != project["id"]
    assert len(reopened.json()["clips"]) == 2
    restored = client.post(url + "/restore", json={"revision": revision, "target": 1})
    assert restored.status_code == 200
    assert restored.json()["clips"] == []


def test_relink_requires_the_exact_original(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    path = "/api/studio/projects"
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    project = client.post(path, json={"name": "Relink"}).json()
    url = f"{path}/{project['id']}"
    source = source_bytes()
    item = client.post(url + "/assets", files={"file": ("original.wav", source)}).json()
    original, _ = studio.media_paths(project["id"], item)
    original.unlink()
    assert client.get(url).json()["assets"][0]["available"] is False
    endpoint = f"{url}/assets/{item['id']}/relink"
    assert client.post(endpoint, files={"file": ("different.wav", b"other bytes")}).status_code == 422
    assert not original.exists()
    assert client.post(endpoint, files={"file": ("moved.wav", source)}).status_code == 200
    assert original.read_bytes() == source


def test_studio_resume_reopens_current_media_position_without_an_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    path = "/api/studio/projects"
    project = client.post(path, json={"name": "Interview"}).json()
    url = f"{path}/{project['id']}"
    preview = url + "/resume-preview"
    position = url + "/resume-position"
    assert client.get(path).json()["resume_project_id"] is None
    assert client.get(preview).json()["time"] == 0
    assert client.get(preview).json()["duration"] == 0

    media = client.post(url + "/assets", files={"file": ("Interview.wav", source_bytes())}).json()
    document = {field: project[field] for field in studio.StudioDocument.model_fields}
    document["clips"] = [{"id": "clip-take", "asset_id": media["id"], "track_id": "track-1",
                          "start": 2, "in_point": .2, "out_point": .9}]
    document["markers"] = [{"time": 2.45, "label": "Check level", "note": "Quiet answer"}]
    saved = client.put(url, json={"revision": 1, "label": "Started edit", "document": document}).json()
    newer = client.post(path, json={"name": "Empty session"}).json()
    for route, method in ((preview, "GET"), (position, "PUT")):
        body = {"json": {"revision": 2, "time": 2.4}} if method == "PUT" else {}
        assert client.request(method, route, headers={"Origin": "https://example.org"}, **body).status_code == 403
    assert client.put(position, json={"revision": 2, "time": 2.4, "opened": True}).json() == {
        "revision": 2, "time": 2.4,
    }
    recent = client.get(path).json()
    assert recent["resume_project_id"] == project["id"]
    assert {item["id"] for item in recent["projects"]} == {project["id"], newer["id"]}

    # A new client and DB connection observe the same cursor.
    restarted_client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    read = restarted_client.get(preview)
    assert read.headers["cache-control"] == "no-store"
    info = read.json()
    assert info["time"] == pytest.approx(2.4)
    assert info["duration"] == pytest.approx(2.7)
    clip = info["tracks"][0]["clips"][0]
    assert {key: value for key, value in clip.items() if key != "peaks"} == {
        "id": "clip-take", "start": 2, "end": pytest.approx(2.7), "title": "Interview.wav",
    }
    assert 0 < len(clip["peaks"]) <= 64
    assert all(0 < peak < 1 for peak in clip["peaks"])
    assert studio._resume_clip_peaks(document["clips"][0], {"duration": 1, "peaks": [i / 10 for i in range(10)]}) == [
        .2, .3, .4, .5, .6, .7, .8,
    ]
    assert len(studio._resume_clip_peaks(document["clips"][0], {"duration": 1, "peaks": [.5] * 1000})) == 64
    assert studio._resume_clip_peaks(document["clips"][0], {"duration": 1}) == []
    assert info["markers"] == [{"id": "marker-0", "time": 2.45, "label": "Check level", "note": "Quiet answer"}]
    canonical = restarted_client.get(url).json()
    assert canonical == saved
    reopened = restarted_client.get(url, params={"include_resume": "true"}).json()
    assert reopened["resume_time"] == pytest.approx(2.4)
    assert reopened["history"] == saved["history"]
    assert reopened["revision"] == saved["revision"]
    assert reopened["can_undo"] == saved["can_undo"]

    document["clips"][0]["start"] = 4
    assert client.put(url, json={"revision": 2, "label": "Moved clip", "document": document}).status_code == 200
    assert client.get(preview).json()["time"] == pytest.approx(4.4)
    assert client.put(position, json={"revision": 2, "time": 2.5}).status_code == 409
    assert client.get(preview).json()["time"] == pytest.approx(4.4)

    document["clips"] = []
    assert client.put(url, json={"revision": 3, "label": "Removed clip", "document": document}).status_code == 200
    assert client.get(preview).json()["time"] == 0
    assert client.get(preview).json()["duration"] == pytest.approx(2.45)


def test_studio_persistent_undo_and_shared_file_identity(tmp_path, monkeypatch):
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    path = "/api/studio/projects"
    original = source_bytes()
    digest = hashlib.sha256(original).hexdigest()

    def create(name):
        project = client.post(path, json={"name": name}).json()
        return project, f"{path}/{project['id']}"

    def upload(url, package, expected=""):
        return client.post(url + "/file-identities", files={"file": ("file.zip", package)},
                           data={"expected_fingerprint": expected})

    def assemble(manifest, media=original):
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("File Identity.json", json.dumps(manifest))
            archive.writestr("Media/original.wav", media)
        return package.getvalue()

    monkeypatch.setattr(studio, "DATA_DIR", tmp_path / "first")
    project, first = create("First editor")
    item = client.post(first + "/assets", files={"file": ("original.wav", original)}).json()
    endpoint = f"{first}/assets/{item['id']}/identity"
    document = template(project, item)
    document["captions"] = [{"id": "cue", "asset_id": item["id"], "start": .1, "end": .6,
                             "text": "Ciao hello", "reviewed": True}]
    response = client.put(first, json={"revision": 1, "document": document, "label": "Reviewed source subtitle"})
    assert response.status_code == 200, response.text
    reviewed_at = response.json()["captions"][0]["reviewed_at"]
    response = client.post(first + "/navigate", json={"revision": 2, "direction": "undo"})
    assert response.json()["clips"] == [] and response.json()["can_redo"]
    assert client.get(first).json()["can_redo"]
    response = client.post(first + "/navigate", json={"revision": 3, "direction": "redo"})
    assert response.json()["captions"][0]["reviewed_at"] == reviewed_at
    assert client.post(first + "/navigate", json={"revision": 3, "direction": "undo"}).status_code == 409
    assert client.get(first + "/captions/vtt?revision=4").status_code == 200
    record = client.get(endpoint).json()
    assert record["identity"] == f"sha256:{digest}"
    assert record["c2pa"]["status"] == "missing"
    first_key = record["local_signer_fingerprint"]
    assert all([proof["fingerprint"] for proof in event["signatures"]] == [first_key] for event in record["events"])
    assert {"Undo · restored state from r1", "Redo · restored state from r2", "Exported VTT subtitles"}.issubset(
        {event["action"] for event in record["events"]})

    package = client.get(endpoint + "?package=true").content
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        manifest = json.loads(archive.read("File Identity.json"))
        assert archive.read("Media/original.wav") == original
        assert "local_event_ids" not in manifest
        signature = manifest["register_signature"]
        signed = {key: value for key, value in manifest.items() if key != "register_signature"}
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(signature["public_key"])).verify(
            bytes.fromhex(signature["value"]), identity.canonical([identity.REGISTER_DOMAIN, signed]))

    monkeypatch.setattr(studio, "DATA_DIR", tmp_path / "second")
    peer, second = create("Second editor")
    assert upload(second, package, "0" * 64).status_code == 422
    peer_item = upload(second, package, first_key.upper()).json()
    assert peer_item["signature"] == {"status": "verified", "fingerprint": first_key, "expected_key_matched": True}
    replay = upload(second, package)
    assert replay.status_code == 200 and replay.json()["reused"]
    assert replay.json()["id"] == peer_item["id"]
    peer_endpoint = f"{second}/assets/{peer_item['id']}/identity"
    peer_record = client.get(peer_endpoint).json()
    original_ids = {event["id"] for event in record["events"]}
    assert len(original_ids & {event["id"] for event in peer_record["events"]}) == len(original_ids)
    assert not original_ids.intersection(peer_record["local_event_ids"])
    peer_document = template(peer, peer_item)
    assert client.put(second, json={"revision": 1, "document": peer_document, "label": "Second editor trim"}).status_code == 200
    revised_package = client.get(peer_endpoint + "?package=true").content

    count = len(client.get(second).json()["assets"])
    assert upload(second, assemble(manifest, original[:-1] + bytes([original[-1] ^ 1]))).status_code == 422
    assert len(client.get(second).json()["assets"]) == count
    manifest["events"][0]["action"] = "Changed activity"
    assert upload(second, assemble(manifest)).status_code == 422

    # A new envelope can be signed by another installation, but its signer
    # cannot alter an existing signed event even after recomputing the event ID.
    manifest.pop("register_signature")
    event = manifest["events"][0]
    event["id"] = identity.event_id(digest, {key: value for key, value in event.items()
                                            if key not in {"id", "signatures"}})
    manifest["register_signature"] = identity.sign(Ed25519PrivateKey.generate(), [identity.REGISTER_DOMAIN, manifest])
    rejected = upload(second, assemble(manifest))
    assert rejected.status_code == 422 and "signature could not be verified" in rejected.json()["detail"]
    assert len(client.get(second).json()["assets"]) == count

    manifest["schema"] = "audioenhancermax.file-identity/v1"
    manifest.pop("register_signature")
    assert upload(second, assemble(manifest)).status_code == 422

    monkeypatch.setattr(studio, "DATA_DIR", tmp_path / "first")
    assert upload(first, revised_package).status_code == 200
    returned = client.get(endpoint).json()
    peer_event = next(event for event in returned["events"] if event["action"] == "Second editor trim")
    assert [proof["fingerprint"] for proof in peer_event["signatures"]] == [peer_record["local_signer_fingerprint"]]
    assert returned["local_signer_fingerprint"] == first_key != peer_record["local_signer_fingerprint"]
    assert len({event["id"] for event in returned["events"]}) == len(returned["events"])


def test_studio_local_signer_trust_and_rotation(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    roster = "/api/studio/trusted-signers"
    projects = "/api/studio/projects"
    media = source_bytes()
    project = client.post(projects, json={"name": "Trust QA"}).json()
    url = f"{projects}/{project['id']}"
    asset = client.post(url + "/assets", files={"file": ("sample.wav", media)}).json()
    identity_url = f"{url}/assets/{asset['id']}/identity"
    endpoint = url + "/file-identities"
    with zipfile.ZipFile(io.BytesIO(client.get(identity_url + "?package=true").content)) as archive:
        body = json.loads(archive.read("File Identity.json"))
    body.pop("register_signature")

    def package(key):
        manifest = {**body, "register_signature": identity.sign(key, [identity.REGISTER_DOMAIN, body])}
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("File Identity.json", json.dumps(manifest))
            archive.writestr("Media/sample.wav", media)
        return output.getvalue()

    def import_zip(zip_bytes, signer=""):
        return client.post(endpoint, files={"file": ("identity.zip", zip_bytes)}, data={"expected_signer": signer})

    key1, key2 = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    first, second = package(key1), package(key2)
    fingerprint1, fingerprint2 = map(identity.key_fingerprint, (key1, key2))
    assert import_zip(first).json()["signer_trust"] == {"status": "unknown", "previous_trusted_signers": []}
    assert client.get(roster).json() == []
    added = client.post(roster, json={"name": "Editor", "fingerprint": fingerprint1.upper()})
    signer = added.json()[0]
    assert signer["fingerprint"] == fingerprint1
    assert client.post(roster, json={"name": "editor", "fingerprint": fingerprint2}).status_code == 409
    assert import_zip(first, signer["id"]).json()["signer_trust"] == {"status": "trusted", "name": "Editor"}
    before = len(client.get(identity_url).json()["events"])
    changed = import_zip(second, signer["id"])
    assert changed.status_code == 409 and "Signing key changed for Editor" in changed.json()["detail"]
    assert len(client.get(identity_url).json()["events"]) == before
    assert import_zip(second).json()["signer_trust"] == {"status": "unknown", "previous_trusted_signers": ["Editor"]}

    entry = f"{roster}/{signer['id']}"
    rotation = client.put(entry, json={"previous_fingerprint": fingerprint1, "fingerprint": fingerprint2})
    assert rotation.status_code == 200 and rotation.json()[0]["fingerprint"] == fingerprint2
    assert import_zip(first).json()["signer_trust"] == {"status": "retired", "name": "Editor"}
    assert import_zip(first, signer["id"]).status_code == 409
    assert import_zip(second, signer["id"]).json()["signer_trust"] == {"status": "trusted", "name": "Editor"}
    assert client.delete(entry, params={"fingerprint": fingerprint1}).status_code == 409
    assert client.delete(entry, params={"fingerprint": fingerprint2}).json() == []
    assert import_zip(second).json()["signer_trust"]["status"] == "unknown"
    assert client.get(roster, headers={"Origin": "https://example.org"}).status_code == 403
    with zipfile.ZipFile(io.BytesIO(client.get(identity_url + "?package=true").content)) as archive:
        assert b"event_signer_trust" not in archive.read("File Identity.json")


def test_studio_approved_revisions_survive_offline_branches_and_merge(tmp_path, monkeypatch):
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 14011))
    base = "/api/studio/projects"
    wav = source_bytes()

    def project(name, packet=None):
        state = client.post(base, json={"name": name}).json()
        url = f"{base}/{state['id']}"
        asset = transfer(url, packet) if packet else client.post(
            url + "/assets", files={"file": ("sample.wav", wav)}
        ).json()
        return state, url, asset

    def transfer(url, packet):
        result = client.post(url + "/file-identities", files={"file": ("work.zip", packet)})
        assert result.status_code == 200, result.text
        return result.json()

    def save(state, url, asset, text, reviewed):
        document = template(state, asset)
        document["captions"] = [{"id": "cue", "asset_id": asset["id"], "start": .1, "end": .4,
                                 "text": text, "reviewed": reviewed}]
        response = client.put(url, json={"revision": state["revision"], "document": document, "label": "Update cue"})
        assert response.status_code == 200, response.text
        return response.json()

    def approve(state, url, asset, parents=(), official=False):
        return client.post(f"{url}/assets/{asset['id']}/approvals", json={
            "revision": state["revision"], "format": "vtt", "parents": list(parents), "official": official,
        })

    def pack(url, asset):
        response = client.get(f"{url}/assets/{asset['id']}/identity?package=true")
        assert response.status_code == 200, response.text
        return response.content

    first_store, second_store = tmp_path / "first", tmp_path / "second"
    monkeypatch.setattr(studio, "DATA_DIR", first_store)
    state, first, source = project("Owner")
    state = save(state, first, source, "Draft", False)
    assert approve(state, first, source).status_code == 422
    state = save(state, first, source, "Draft", True)
    initial = approve(state, first, source)
    assert initial.status_code == 200, initial.text
    root = initial.json()["approvals"][0]
    original = pack(first, source)
    state = save(state, first, source, "Owner change", False)
    state = save(state, first, source, "Owner change", True)
    left = approve(state, first, source, [root["id"]]).json()["approvals"][-1]

    monkeypatch.setattr(studio, "DATA_DIR", second_store)
    peer, second, peer_source = project("Peer", original)
    peer = save(peer, second, peer_source, "Peer change", True)
    right = approve(peer, second, peer_source, [root["id"]]).json()["approvals"][-1]
    assert left["work_id"] == root["work_id"] == right["work_id"]
    assert left["fingerprint"] != right["fingerprint"]
    assert approve(peer, second, peer_source, [right["id"]], official=True).status_code == 422
    peer_packet = pack(second, peer_source)

    monkeypatch.setattr(studio, "DATA_DIR", first_store)
    assert transfer(first, peer_packet)["reused"]
    assert transfer(first, peer_packet)["reused"]
    endpoint = f"{first}/assets/{source['id']}/identity"
    history = client.get(endpoint).json()["approvals"]
    assert {node["id"] for node in history if node["head"]} == {left["id"], right["id"]}
    assert approve(state, first, source, [left["id"]], official=True).status_code == 422
    done = approve(state, first, source, [left["id"], right["id"]], official=True)
    assert done.status_code == 200, done.text
    head, = [node for node in done.json()["approvals"] if node["head"]]
    assert head["action"] == "official" and head["parents"] == sorted([left["id"], right["id"]])
    assert head["fingerprint"] == root["fingerprint"]
    final = pack(first, source)
    with zipfile.ZipFile(io.BytesIO(final)) as archive:
        manifest = json.loads(archive.read("File Identity.json"))
    nodes = manifest["approvals"]
    assert len(studio_approvals.verify_nodes(nodes, source["sha256"])) == 4
    nodes[-1]["subtitles"] += "tampered"
    manifest.pop("register_signature")
    manifest["register_signature"] = identity.sign(Ed25519PrivateKey.generate(), [identity.REGISTER_DOMAIN, manifest])
    altered = io.BytesIO()
    with zipfile.ZipFile(altered, "w") as archive:
        archive.writestr("File Identity.json", json.dumps(manifest))
        archive.writestr("Media/sample.wav", wav)
    rejected = client.post(first + "/file-identities", files={"file": ("bad.zip", altered.getvalue())})
    assert rejected.status_code == 422
    assert "evidence" in rejected.json()["detail"]

    derived_media = wav[:-1] + bytes([wav[-1] ^ 1])
    derived = client.post(first + "/assets", files={"file": ("derived.wav", derived_media)}).json()
    assert derived["sha256"] != source["sha256"]
    state = save(state, first, derived, "Revised audio", False)
    state = save(state, first, derived, "Revised audio", True)
    linked = approve(state, first, derived, [head["id"]])
    assert linked.status_code == 200, linked.text
    revision = linked.json()["approvals"][-1]
    assert revision["work_id"] == root["work_id"] and revision["media_sha256"] == derived["sha256"]
    derived_package = pack(first, derived)
    with zipfile.ZipFile(io.BytesIO(derived_package)) as archive:
        manifest = json.loads(archive.read("File Identity.json"))
        assert archive.read("Media/derived.wav") == derived_media
    assert len(studio_approvals.verify_nodes(manifest["approvals"], derived["sha256"])) == 5

    monkeypatch.setattr(studio, "DATA_DIR", second_store)
    imported_derived = transfer(second, derived_package)
    assert imported_derived["sha256"] == derived["sha256"]


def test_studio_marker_notes_keep_individual_undo_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    assert studio.StudioMarker(time=0, label="Existing").model_dump() == {"time": 0.0, "label": "Existing"}
    project = studio.create_project("Precision notes")
    project_id = project["id"]

    def save_note(project, number):
        document = {key: project[key] for key in studio.StudioDocument.model_fields}
        document["markers"] = [{"time": 0.1234, "label": "Edit point", "note": f"Note {number}"}]
        return studio.save_project(project_id, project["revision"], studio.StudioDocument.model_validate(document),
                                   "Edited marker")

    for number in range(1, studio.MAX_HISTORY + 2):
        project = save_note(project, number)

    for number in range(studio.MAX_HISTORY, 1, -1):
        assert studio.get_project(project_id)["can_undo"]
        project = studio.navigate_project(project_id, project["revision"], "undo")
        assert project["markers"] == [{"time": 0.1234, "label": "Edit point", "note": f"Note {number}"}]
    assert not project["can_undo"]

    for number in range(3, studio.MAX_HISTORY + 2):
        assert studio.get_project(project_id)["can_redo"]
        project = studio.navigate_project(project_id, project["revision"], "redo")
        assert project["markers"][0]["note"] == f"Note {number}"
    assert not project["can_redo"]

    project = studio.navigate_project(project_id, project["revision"], "undo")
    assert project["can_redo"]
    project = save_note(project, 1000)
    assert not project["can_redo"]
    assert project["markers"][0]["note"] == "Note 1000"
