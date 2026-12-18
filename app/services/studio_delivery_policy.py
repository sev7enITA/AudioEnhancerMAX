"""Versioned, deterministic technical gates for selected Studio deliveries."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from app.services import project_studio as studio, studio_file_identity, wave_structure

ArchivePolicy = Literal["studio-wave-archive-v1"]

ARCHIVE = {
    "id": "studio-wave-archive-v1",
    "version": "1.0.0",
    "preflight": [
        {"id": "wav-requested", "field": "format", "expected": "wav"},
        {"id": "audio-present", "field": "audible_timeline", "expected": True},
    ],
    "delivery": [
        {"id": "complete-wave-map", "field": "layout", "expected": "mapped"},
        {"id": "linear-pcm", "field": "format_tag", "expected": 1},
        {"id": "archive-sample-rate", "field": "sample_rate_hz", "expected": 48000},
        {"id": "stereo", "field": "channels", "expected": 2},
        {"id": "pcm-word-length", "field": "bits_per_sample", "expected": 24},
        {"id": "no-mix-overload", "field": "mix_clipped", "expected": False},
    ],
}

MINIMIZED = {
    "id": "studio-minimized-wave-v1",
    "version": "1.0.0",
    "delivery": [
        {"id": "only-format-and-pcm", "field": "structure_checked", "expected": True},
        {"id": "all-selected-frames-silent", "field": "silence_checked", "expected": True},
    ],
}


def evaluate(policy: dict, phase: str, facts: dict) -> dict:
    checked = []
    for rule in policy[phase]:
        field = rule["field"]
        expected = rule["expected"]
        observed = facts.get(field)
        passed = type(observed) is type(expected) and observed == expected
        checked.append({**rule, "observed": observed, "result": "pass" if passed else "fail"})
    return {
        "policy": policy,
        "policy_sha256": sha256(studio_file_identity.canonical(policy)).hexdigest(),
        "phase": phase,
        "result": "pass" if all(item["result"] == "pass" for item in checked) else "blocked",
        "rules": checked,
    }


def archive_preflight(project: dict, fmt: str) -> dict:
    audible = {track["id"] for track in project["tracks"] if not track["muted"]}
    return {
        **evaluate(ARCHIVE, "preflight", {
            "format": fmt,
            "audible_timeline": any(clip["track_id"] in audible for clip in project["clips"]),
        }),
        "project_id": project["id"],
        "revision": project["revision"],
    }


def unmet_rules(evidence: dict) -> str:
    return ", ".join(item["id"] for item in evidence["rules"] if item["result"] != "pass")


def render_archive(project: dict, destination: Path, fmt: str, progress) -> tuple[dict, dict]:
    preparation = archive_preflight(project, fmt)
    if preparation["result"] != "pass":
        raise ValueError(f"WAV archive preflight blocked this revision. Check {unmet_rules(preparation)}.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".archive-", dir=destination.parent) as temp:
        candidate = Path(temp) / "candidate.wav"
        outcome = studio.render_audio(project, candidate, fmt, lambda percent: progress(percent * 0.9))
        with candidate.open("rb") as stream:
            structure = wave_structure.inspect(stream, candidate.stat().st_size)
        geometry = structure["wave_format"] or {}
        evidence = evaluate(ARCHIVE, "delivery", {
            "layout": structure["status"] if structure["container"] == "RIFF" else "not-covered",
            "format_tag": geometry.get("tag"),
            "sample_rate_hz": geometry.get("sample_rate_hz"),
            "channels": geometry.get("channels"),
            "bits_per_sample": geometry.get("bits_per_sample"),
            "mix_clipped": outcome["clipped"],
        })
        if evidence["result"] != "pass":
            raise ValueError(f"WAV archive checks blocked this render. Check {unmet_rules(evidence)}.")
        candidate.replace(destination)
    return outcome, {"preflight": preparation, "delivery": evidence, "output_sha256": outcome["sha256"]}
