"""Portable FCPXML audio-edit package for a saved Studio revision."""
from __future__ import annotations

from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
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
            for index, clip in enumerate(sorted(clips, key=lambda value: (value["first_frame"], value["lane"])), 1):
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
                "document_sha256": sha256(studio_file_identity.canonical(
                    {key: project[key] for key in studio.StudioDocument.model_fields}
                )).hexdigest(),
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
