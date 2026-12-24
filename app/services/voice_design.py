"""Local user-designed voices with a frozen, auditioned reference."""

import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from typing import Literal
from uuid import uuid4

import soundfile as sf
from pydantic import BaseModel, ConfigDict, Field

from app.config import DATA_DIR
from app.services import expressive_voice as engine
from app.services.artifact_store import atomic_json, sha256_file

ROOT = DATA_DIR / "voice-design"
ID = re.compile(r"[a-f0-9]{32}")
LOCALES = {"it-IT": "Italian", "en-US": "English"}
PREFIX = "qwen3_custom_"


class DesignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=3, max_length=500)
    script: str = Field(min_length=4, max_length=400)
    language: Literal["it-IT", "en-US"]
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


def folder(voice_id: str) -> Path:
    if not ID.fullmatch(voice_id):
        raise ValueError("Invalid voice design identity.")
    return ROOT / voice_id


def load(voice_id: str, *, saved: bool = True) -> dict:
    directory = folder(voice_id)
    data = json.loads((directory / "voice.json").read_bytes())
    if data["id"] != voice_id or (saved and not (directory / "accepted.json").is_file()):
        raise FileNotFoundError("Voice design is unavailable.")
    return data


def available() -> bool:
    return engine.is_available() and engine.paola_model_dir() is not None


def preview(request: DesignRequest) -> dict:
    if not available():
        raise ValueError("Install the Qwen3 VoiceDesign pack and the local Qwen3 Base runtime for reusable designed voices.")
    seed = request.seed if request.seed is not None else secrets.randbelow(2**31)
    identity = uuid4().hex
    ROOT.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".voice-design-", dir=ROOT) as temp:
        staging = Path(temp) / "take"
        staging.mkdir(mode=0o700)
        script = staging / "reference.txt"
        script.write_text(request.script, encoding="utf-8")
        instruction = Path(temp) / "instruction.txt"
        instruction.write_text(request.description, encoding="utf-8")
        wav = staging / "reference.wav"
        try:
            engine.run_offline(engine.runtime_python(), [str(engine.WORKER), "--model", str(engine.model_dir()),
                               "--language", LOCALES[request.language], "--text-file", str(script),
                               "--instruct-file", str(instruction), "--output", str(wav), "--design-seed", str(seed)],
                               timeout=300)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            raise ValueError("Qwen3 VoiceDesign could not render this provino locally.") from error
        data = {**request.model_dump(exclude={"script"}), "seed": seed, "id": identity,
                "reference_sha256": sha256_file(wav), "reference_text_sha256": sha256_file(script),
                "design_model": engine.manifest()["model"], "design_revision": engine.manifest()["revision"]}
        atomic_json(staging / "voice.json", data)
        staging.replace(folder(identity))
    return {**data, "audio_url": f"/api/voice-production/design/{identity}/preview.wav"}


def accept(voice_id: str, expected_hash: str) -> dict:
    data = load(voice_id, saved=False)
    directory = folder(voice_id)
    if expected_hash != data["reference_sha256"] or sha256_file(directory / "reference.wav") != expected_hash:
        raise ValueError("The auditioned reference changed. Render another preview.")
    atomic_json(directory / "accepted.json", {"reference_sha256": expected_hash})
    return {"voice_id": PREFIX + voice_id, "name": data["name"], "language": data["language"]}


def voices() -> list[dict]:
    if not engine._runtime_available() or engine.paola_model_dir() is None:
        return []
    entries = []
    for path in sorted(ROOT.glob("*/accepted.json")):
        try:
            data = load(path.parent.name)
        except (FileNotFoundError, ValueError, KeyError):
            continue
        entries.append({"id": PREFIX + data["id"], "name": data["name"], "language": data["language"],
                        "engine": engine.ENGINE, "designed": True, "reference_sha256": data["reference_sha256"]})
    return entries


def synthesize(voice_id: str, text: str, speed: float) -> tuple:
    data = load(voice_id)
    directory = folder(voice_id)
    base_model = engine.paola_model_dir()
    if base_model is None or not engine._runtime_available():
        raise ValueError("The local Qwen3 Base runtime is required for this designed voice.")
    with tempfile.TemporaryDirectory(prefix="aemax-design-speak-") as temp:
        stage = Path(temp)
        for name, key in (("reference.wav", "reference_sha256"), ("reference.txt", "reference_text_sha256")):
            destination = stage / name
            shutil.copyfile(directory / name, destination)
            if sha256_file(destination) != data[key]:
                raise ValueError("The approved voice reference has changed.")
        payload = stage / "script.json"
        payload.write_text(json.dumps([text], ensure_ascii=False), encoding="utf-8")
        try:
            engine.run_offline(engine.runtime_python(), [str(engine.WORKER), "--model", str(base_model),
                               "--language", LOCALES[data["language"]], "--reference-request", str(payload),
                               "--reference-dir", str(stage), "--seed", str(data["seed"])], timeout=300)
            wave, rate = sf.read(stage / "0.wav", dtype="float32")
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            raise ValueError("Could not render with the approved local voice reference.") from error
    return engine._tempo(wave, rate, speed), rate, {
        "voice_id": PREFIX + voice_id, "voice_name": data["name"], "language": data["language"],
        "model": engine.PAOLA_MODEL, "model_revision": engine.PAOLA_REVISION, "execution": "local-metal",
        "voice_reference_sha256": data["reference_sha256"],
    }
