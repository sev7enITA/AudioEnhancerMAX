"""Portable FCPXML audio-edit package for a saved Studio revision."""
from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Callable
import xml.etree.ElementTree as ET
import zipfile

import soundfile as sf

from app.release import APP_BUILD, APP_VERSION
from app.services import project_studio as studio, studio_file_identity

SCHEMA = "audioenhancermax.studio-fcpxml/v1"
XML_VERSION = "1.10"
FRAME_DURATION = studio.RATE // 25
BUNDLE = "AudioEnhancerMAX Studio.fcpxmld"
MAX_MEDIA_BYTES = 4 * 1024**3
MAX_RETURN_BYTES = 2 * 1024**2
RETURN_SCHEMA = "audioenhancermax.studio-fcpxml-return/v1"
TIME_PATTERN = re.compile(r"[0-9]{1,14}(?:/[1-9][0-9]{0,9})?s")


def _time(samples: int) -> str:
    fraction = Fraction(samples, studio.RATE)
    return f"{fraction.numerator}/{fraction.denominator}s" if fraction.denominator != 1 else f"{fraction.numerator}s"


def _clips(project: dict) -> list[dict]:
    planned = []
    preceding_lanes = 0
    for track in project["tracks"]:
        if track["muted"]:
            continue
        stops: list[int] = []
        clips = sorted((item for item in project["clips"] if item["track_id"] == track["id"]),
                       key=lambda item: (item["start"], item["id"]))
        for clip in clips:
            first = round(clip["start"] * studio.RATE)
            stop = round(studio.clip_end(clip) * studio.RATE)
            if stop <= first:
                raise ValueError("An audible clip is shorter than one sample frame.")
            lane = next((index for index, end in enumerate(stops) if end <= first), len(stops))
            if lane == len(stops):
                stops.append(stop)
            else:
                stops[lane] = stop
            planned.append({
                "clip_id": clip["id"], "track_id": track["id"], "asset_id": clip["asset_id"],
                "first_frame": first, "source_first_frame": round(clip["in_point"] * studio.RATE),
                "frames": stop - first, "lane": -(preceding_lanes + lane + 1),
            })
        preceding_lanes += len(stops)
    if not planned:
        raise ValueError("Add at least one clip to an unmuted track before exporting a timeline.")
    return planned


def document_digest(project: dict) -> str:
    fields = {key: project[key] for key in studio.StudioDocument.model_fields}
    return sha256(studio_file_identity.canonical(fields)).hexdigest()


def _ordered(clips: list[dict]) -> list[dict]:
    return sorted(clips, key=lambda clip: (clip["first_frame"], clip["lane"]))


def _copy_verified(archive: zipfile.ZipFile, entry: str, pcm: Path, expected_digest: str) -> str:
    digest = sha256()
    with pcm.open("rb") as stream, archive.open(entry, "w", force_zip64=True) as target:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            target.write(chunk)
    if digest.hexdigest() != expected_digest:
        raise ValueError("Prepared media changed during the timeline export.")
    return expected_digest


def export_package(project: dict, directory: Path, identity: str, progress: Callable[[float], None]) -> dict:
    clips = _clips(project)
    sources = {asset["id"]: asset for asset in project["assets"]}
    asset_ids = list(dict.fromkeys(clip["asset_id"] for clip in clips))
    if any(not sources[key].get("pcm_sha256") for key in asset_ids):
        raise ValueError("Prepare the source again to verify its PCM digest.")
    source_paths = {key: studio.checked_pcm(project["id"], sources[key]) for key in asset_ids}
    if sum(path.stat().st_size for path in source_paths.values()) > MAX_MEDIA_BYTES:
        raise ValueError("The prepared media exceeds the 4 GiB exchange-package limit.")

    root = ET.Element("fcpxml", {"version": XML_VERSION})
    resources = ET.SubElement(root, "resources")
    ET.SubElement(resources, "format", {
        "id": "r1", "name": "FFVideoFormat1080p25", "frameDuration": "1/25s", "width": "1920", "height": "1080",
    })
    event = ET.SubElement(root, "event", {"name": "AudioEnhancerMAX Studio"})
    edit = ET.SubElement(event, "project", {"name": f"Studio revision {project['revision']}"})
    audible_end = max(clip["first_frame"] + clip["frames"] for clip in clips)
    carrier_end = (audible_end + FRAME_DURATION - 1) // FRAME_DURATION * FRAME_DURATION
    sequence = ET.SubElement(edit, "sequence", {
        "format": "r1", "duration": _time(carrier_end), "tcStart": "0s", "audioLayout": "stereo", "audioRate": "48k",
    })
    spine = ET.SubElement(sequence, "spine")
    gap = ET.SubElement(spine, "gap", {"name": "Studio audio timeline", "offset": "0s",
                                     "start": "0s", "duration": _time(carrier_end)})
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".timeline-", dir=directory) as temp:
        stage = Path(temp)
        zippath = stage / "timeline.zip"
        mappings = {}
        with zipfile.ZipFile(zippath, "w", compression=zipfile.ZIP_STORED) as archive:
            for index, key in enumerate(asset_ids, 1):
                source = sources[key]
                expected = source["pcm_sha256"]
                ref = f"r{index + 1}"
                path = f"Media/source-{index:03d}.wav"
                with sf.SoundFile(source_paths[key]) as audio:
                    if audio.samplerate != studio.RATE or audio.channels != 2 or audio.subtype != "PCM_24":
                        raise ValueError("The prepared media is not the expected Studio PCM format.")
                    frames = len(audio)
                resource = ET.SubElement(resources, "asset", {
                    "id": ref, "name": f"Studio source {index}", "start": "0s", "duration": _time(frames),
                    "hasAudio": "1", "audioSources": "1", "audioChannels": "2", "audioRate": "48000",
                })
                ET.SubElement(resource, "media-rep", {"kind": "original-media", "src": "./" + path})
                pcm_digest = _copy_verified(archive, f"{BUNDLE}/{path}", source_paths[key], expected)
                mappings[key] = {"ref": ref, "file": path, "frames": frames, "sha256": pcm_digest}
                progress(0.9 * index / len(asset_ids))
            for index, clip in enumerate(_ordered(clips), 1):
                resource = mappings[clip["asset_id"]]
                if clip["source_first_frame"] + clip["frames"] > resource["frames"]:
                    raise ValueError("A source trim extends beyond the prepared audio.")
                ET.SubElement(gap, "asset-clip", {
                    "ref": resource["ref"], "name": f"Studio clip {index}", "offset": _time(clip["first_frame"]),
                    "start": _time(clip["source_first_frame"]), "duration": _time(clip["frames"]),
                    "lane": str(clip["lane"]), "srcEnable": "audio",
                })
            xml = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="utf-8")
            report = {
                "schema": SCHEMA, "revision": project["revision"], "project_id": project["id"],
                "document_sha256": document_digest(project),
                "app_version": APP_VERSION, "app_build": APP_BUILD,
                "format_version": XML_VERSION, "sample_rate_hz": studio.RATE,
                "includes_source_audio_outside_trims": True,
                "approval_status": "not_attested",
                "audio_timeline_frames": audible_end, "carrier_timeline_frames": carrier_end,
                "included": "audio clip placement and source trims",
                "unmapped": ["mix gain", "effects", "automation", "crossfades", "captions", "video"],
                "files": mappings, "clips": clips,
                "xml_sha256": sha256(xml).hexdigest(),
            }
            archive.writestr(f"{BUNDLE}/Info.fcpxml", xml)
            archive.writestr("Studio Exchange Report.json", json.dumps(report, indent=2, sort_keys=True) + "\n")
        package_digest = studio.sha256_file(zippath)
        (stage / "report.json").write_text(
            json.dumps({**report, "package_sha256": package_digest}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        stage.rename(directory / f"{identity}-fcpxml")
    return {"extension": "zip", "sha256": package_digest, "clip_count": len(clips)}



def _sample_time(value: str) -> int:
    if not TIME_PATTERN.fullmatch(value):
        raise ValueError("The returned timeline contains an unsupported time value.")
    frames = Fraction(value[:-1]) * studio.RATE
    if frames.denominator != 1 or frames > studio.MAX_SECONDS * studio.RATE + FRAME_DURATION:
        raise ValueError("Returned clip times must align with Studio sample frames.")
    return int(frames)


def _expected_return(project: dict, report: dict) -> dict:
    entries = _clips(project)
    identity_fields = {
        "schema": SCHEMA, "revision": project["revision"], "project_id": project["id"],
        "document_sha256": document_digest(project), "format_version": XML_VERSION, "clips": entries,
    }
    if any(report.get(key) != value for key, value in identity_fields.items()):
        raise ValueError("The exchange report differs from the active saved project revision.")
    prepared = {asset["id"]: asset for asset in project["assets"]}
    media = {}
    for index, key in enumerate(dict.fromkeys(clip["asset_id"] for clip in entries), 1):
        studio.checked_pcm(project["id"], prepared[key])
        media[key] = f"./Media/source-{index:03d}.wav"
        original = report.get("files", {}).get(key)
        if not isinstance(original, dict) or original.get("sha256") != prepared[key].get("pcm_sha256"):
            raise ValueError("The exchange report cannot identify the original prepared source.")
    return {
        f"Studio clip {index}": {**clip, "media": media[clip["asset_id"]]}
        for index, clip in enumerate(_ordered(entries), 1)
    }


def _return_edit(xml: bytes):
    document = xml.decode("utf-8-sig")
    document = re.sub(r"<!DOCTYPE\s+fcpxml\s*>", "", document, count=1)
    if "<!DOCTYPE" in document or "<!ENTITY" in document:
        raise ValueError("The returned document contains an unsupported declaration.")
    try:
        root = ET.fromstring(document)
    except ET.ParseError as error:
        raise ValueError("Read a valid FCPXML document.") from error
    if root.tag != "fcpxml" or root.get("version") != XML_VERSION:
        raise ValueError("Return an FCPXML 1.10 audio timeline from this exchange.")
    sequences = [*root.findall("./event/project/sequence"), *root.findall("./library/event/project/sequence")]
    if len(sequences) != 1:
        raise ValueError("Return exactly one exchanged Studio sequence.")
    primary = sequences[0].find("spine")
    if primary is None or len(primary) != 1 or primary[0].tag != "gap":
        raise ValueError("Keep the exchange's primary gap and connected audio edit.")
    gap = primary[0]
    if (_sample_time(gap.get("start", "0s")) or _sample_time(gap.get("offset", "0s"))
            or _sample_time(gap.get("duration", "")) != _sample_time(sequences[0].get("duration", ""))):
        raise ValueError("Keep a zero-based primary gap that covers the returned sequence.")
    return root, gap


def inspect_return(project: dict, exchange_report: bytes, returned_xml: bytes) -> tuple[dict, studio.StudioDocument]:
    if any(not 0 < len(value) <= MAX_RETURN_BYTES for value in (exchange_report, returned_xml)):
        raise ValueError("Choose an exchange report and returned FCPXML up to 2 MiB each.")
    try:
        package_report = json.loads(exchange_report)
    except (ValueError, RecursionError) as error:
        raise ValueError("Read a valid Studio exchange report.") from error
    if not isinstance(package_report, dict) or not isinstance(package_report.get("files"), dict):
        raise ValueError("Use the report downloaded with the original Studio exchange.")
    expected = _expected_return(project, package_report)
    root, gap = _return_edit(returned_xml)
    if any(element.tag != "asset-clip" for element in gap):
        raise ValueError("Keep only the exchanged audio clips connected to the primary gap.")
    references = {}
    for asset in root.findall("./resources/asset"):
        media = asset.findall("./media-rep[@kind='original-media']")
        key = asset.get("id")
        if not key or key in references or len(media) != 1:
            raise ValueError("Return a single prepared media reference per source.")
        path = media[0].get("src", "")
        references[key] = "./" + path.removeprefix("./")
    document = {key: project[key] for key in studio.StudioDocument.model_fields}
    updated = {clip["id"]: dict(clip) for clip in document["clips"]}
    seen = set()
    changes = []
    for element in gap:
        name = element.get("name")
        item = expected.get(name)
        if item is None or name in seen:
            raise ValueError("Keep the original Studio clip names and include each clip once.")
        if references.get(element.get("ref")) != item["media"] or element.get("lane") != str(item["lane"]):
            raise ValueError("Keep each clip on its exchanged lane with the original relative prepared media.")
        if (any(child.tag not in {"metadata", "note"} for child in element)
                or element.get("enabled", "1") != "1" or element.get("srcEnable", "all") not in {"all", "audio"}
                or "audioStart" in element.attrib or "audioDuration" in element.attrib):
            raise ValueError("Return complete connected audio placements and trims without NLE processing.")
        seen.add(name)
        after = {
            "first_frame": _sample_time(element.get("offset", "")),
            "source_first_frame": _sample_time(element.get("start", "0s")),
            "frames": _sample_time(element.get("duration", "")),
        }
        if after["first_frame"] + after["frames"] > _sample_time(gap.get("duration", "")):
            raise ValueError("A returned clip extends beyond its sequence.")
        before = {key: item[key] for key in after}
        if after == before:
            continue
        changes.append({"clip_id": item["clip_id"], "name": name, "before": before, "after": after})
        updated[item["clip_id"]].update(
            start=after["first_frame"] / studio.RATE,
            in_point=after["source_first_frame"] / studio.RATE,
            out_point=(after["source_first_frame"] + after["frames"]) / studio.RATE,
        )
    if seen != set(expected):
        raise ValueError("Return every Studio clip from the exported revision.")
    document["clips"] = list(updated.values())
    next_document = studio.StudioDocument.model_validate(document)
    studio.validate_timeline(next_document, project["assets"])
    evidence = {
        "schema": RETURN_SCHEMA, "app_version": APP_VERSION, "app_build": APP_BUILD,
        "project_id": project["id"], "source_revision": project["revision"],
        "source_document_sha256": document_digest(project),
        "exchange_report_sha256": sha256(exchange_report).hexdigest(),
        "returned_xml_sha256": sha256(returned_xml).hexdigest(),
        "sample_rate_hz": studio.RATE, "changes": changes,
        "applied": False, "review_status": "pending-human-review",
    }
    evidence["review_sha256"] = sha256(studio_file_identity.canonical(evidence)).hexdigest()
    return evidence, next_document
