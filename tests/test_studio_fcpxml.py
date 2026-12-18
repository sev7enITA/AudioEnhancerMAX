"""Exercise the local Studio exchange job and independently inspect its package."""
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
import json
import xml.etree.ElementTree as ET
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.services import project_studio as studio, studio_file_identity, studio_fcpxml
from tests.test_project_studio import source_bytes
from tests.test_studio_delivery_policy import _job


def test_exchange_preserves_placement_and_trims_with_checked_relative_media(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18859))
    project = local.post("/api/studio/projects", json={"name": "Private studio name"}).json()
    url = f"/api/studio/projects/{project['id']}"
    asset = local.post(f"{url}/assets", files={"file": ("PRIVATE_SOURCE.wav", source_bytes())}).json()
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["tracks"] += [
        {"id": "second", "name": "Private second track"},
        {"id": "hidden", "name": "Private muted track", "muted": True},
    ]
    baseline = {"asset_id": asset["id"], "track_id": "track-1", "out_point": 0.6}
    document["clips"] = [
        {**baseline, "id": "a", "start": 0.000125},
        {**baseline, "id": "b", "start": 0.25, "in_point": 0.2},
        {**baseline, "id": "c", "start": 0.5, "track_id": "second", "gain_db": -6},
        {**baseline, "id": "d", "start": 10, "track_id": "hidden"},
    ]
    saved = local.put(url, json={"revision": 1, "label": "Add clips", "document": document})
    assert saved.status_code == 200, saved.text
    revision = saved.json()["revision"]

    _, job = _job(local, url, revision=revision, kind="fcpxml-delivery")
    assert job["status"] == "complete", job
    result = job["result"]
    response = local.get(result["url"])
    report = local.get(result["report_url"]).json()
    assert response.headers["cache-control"] == "no-store"
    assert result["clip_count"] == 3
    assert report["package_sha256"] == sha256(response.content).hexdigest()
    assert report["revision"] == revision
    assert report["approval_status"] == "not_attested"
    assert report["includes_source_audio_outside_trims"]
    current = local.get(url).json()
    assert current["revision"] == revision
    original = {key: current[key] for key in studio.StudioDocument.model_fields}
    assert sha256(studio_file_identity.canonical(original)).hexdigest() == report["document_sha256"]
    assert report["audio_timeline_frames"] == 52_800
    assert report["carrier_timeline_frames"] == 53_760
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        xml = archive.read(f"{studio_fcpxml.BUNDLE}/Info.fcpxml")
        assert sha256(xml).hexdigest() == report["xml_sha256"]
        internal = json.loads(archive.read("Studio Exchange Report.json"))
        assert internal == {key: value for key, value in report.items() if key != "package_sha256"}
        root = ET.fromstring(xml)
        assert root.attrib["version"] == "1.10"
        assert b"private" not in xml.lower()
        asset_xml = root.find("./resources/asset")
        location = asset_xml.find("media-rep").attrib["src"]
        assert location == "./Media/source-001.wav"
        media = archive.read(f"{studio_fcpxml.BUNDLE}/{location[2:]}")
        assert media == studio.checked_pcm(project["id"], asset).read_bytes()
        assert sha256(media).hexdigest() == report["files"][asset["id"]]["sha256"]
        placed = root.findall("./event/project/sequence/spine/gap/asset-clip")
        assert {clip.attrib["ref"] for clip in placed} == {asset_xml.attrib["id"]}
        assert [
            tuple(Fraction(clip.attrib[attr][:-1]) * studio.RATE for attr in ("offset", "start", "duration"))
            + (int(clip.attrib["lane"]),)
            for clip in placed
        ] == [(6, 0, 28800, -1), (12000, 9600, 19200, -2), (24000, 0, 28800, -3)]

    pcm = studio.checked_pcm(project["id"], asset)
    pcm.write_bytes(b"Changed after Studio prepared the media")
    identity, rejected = _job(local, url, revision=revision, kind="fcpxml-delivery")
    assert rejected["status"] == "error"
    assert local.get(f"{url}/jobs/{identity}/file").status_code == 404
    assert not (studio.project_path(project["id"]) / "output" / f"{identity}-fcpxml").exists()


def test_returned_timing_requires_exact_review_and_preserves_local_processing(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "DATA_DIR", tmp_path)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18859))
    project = local.post("/api/studio/projects", json={"name": "Exchange return"}).json()
    url = f"/api/studio/projects/{project['id']}"
    asset = local.post(f"{url}/assets", files={"file": ("clip.wav", source_bytes())}).json()
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    document["clips"] = [{"id":"first", "asset_id":asset["id"], "track_id":"track-1",
                           "start":0.1, "in_point":0.1, "out_point":0.8, "gain_db":-3, "warmth":20}]
    saved = local.put(url, json={"revision":1,"label":"Add audio","document":document})
    assert saved.status_code == 200
    _, job = _job(local, url, revision=2, kind="fcpxml-delivery")
    assert job["status"] == "complete", job
    result = job["result"]
    original = local.get(result["report_url"]).content
    with zipfile.ZipFile(BytesIO(local.get(result["url"]).content)) as archive:
        root = ET.fromstring(archive.read(f"{studio_fcpxml.BUNDLE}/Info.fcpxml"))
    clip = root.find("./event/project/sequence/spine/gap/asset-clip")

    def exchange(token=None, receipt=original):
        options = {"revision": 2, **({"preview_sha256": token} if token else {})}
        return local.post(url+"/fcpxml-return", data=options, files={
            "exchange_report":("exchange.json",receipt),
            "timeline":("returned.fcpxml",ET.tostring(root, encoding="utf-8")),
        })

    assert exchange().json()["changes"] == []
    clip.set("offset","1/5s")
    clip.set("start","3/20s")
    clip.set("duration","11/20s")
    response = exchange()
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["source_revision"] == 2 and not preview["applied"]
    assert preview["changes"][0]["after"] == {"first_frame":9600,"source_first_frame":7200,"frames":26400}
    assert local.get(url).json()["revision"] == 2

    clip.set("duration","1/2s")
    assert exchange(preview["review_sha256"]).status_code == 409
    clip.set("duration","11/20s")
    clip.set("srcEnable","video")
    assert exchange().status_code == 422
    clip.set("srcEnable","audio")
    media = root.find("./resources/asset/media-rep")
    media.set("src", "file:///unknown/Media/source-001.wav")
    assert exchange().status_code == 422
    media.set("src", "./Media/source-001.wav")
    foreign = json.loads(original)
    foreign["project_id"] = "different"
    assert exchange(receipt=json.dumps(foreign).encode()).status_code == 422

    applied = exchange(preview["review_sha256"])
    assert applied.status_code == 200, applied.text
    revised = applied.json()
    assert revised["revision"] == 3 and revised["fcpxml_evidence"]["output_revision"] == 3
    assert revised["clips"][0]["start"] == 0.2
    assert revised["clips"][0]["in_point"] == 0.15
    assert revised["clips"][0]["out_point"] == 0.7
    assert revised["clips"][0]["gain_db"] == -3 and revised["clips"][0]["warmth"] == 20
    assert exchange(preview["review_sha256"]).status_code == 409
