"""Opt-in adapter for the locally configured RVC Project inference command."""

import json
from math import gcd
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
from pydantic import Field, model_validator

from app.config import APP_STORE_MODE, DATA_DIR
from app.services import project_studio as studio
from app.services.artifact_store import sha256_file

ROOT = DATA_DIR / "models" / "rvc"
MODEL_ID = re.compile(r"[A-Za-z0-9_-]{1,48}")
DIGEST = re.compile(r"[a-f0-9]{64}")


class Conversion(studio.StudioModel):
    model: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    second_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,48}$")
    mix: float = Field(default=0.5, ge=0, le=1)
    permission: bool

    @model_validator(mode="after")
    def authorized(self):
        if not self.permission:
            raise ValueError("Confirm permission to transform the recording and use each target voice.")
        if self.second_model == self.model:
            raise ValueError("Choose two different targets for a voice blend.")
        return self


def executable() -> Path | None:
    configured = Path(os.environ.get("AEMAX_RVC_CLI", ""))
    sandbox = Path("/usr/bin/sandbox-exec")
    if (APP_STORE_MODE or sys.platform != "darwin" or not sandbox.is_file() or not configured.is_absolute()
            or not configured.is_file() or not os.access(configured, os.X_OK)):
        return None
    return configured


def _registered() -> dict:
    manifest = ROOT / "registered.json"
    if not manifest.is_file() or manifest.is_symlink() or manifest.stat().st_size > 16_384:
        return {}
    try:
        data = json.loads(manifest.read_bytes())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in list(data.items())[:40]
            if MODEL_ID.fullmatch(key) and isinstance(value, str) and DIGEST.fullmatch(value)}


def targets() -> dict:
    return {"configured": executable() is not None, "models": [name for name in sorted(_registered())
            if (ROOT / f"{name}.pth").is_file() and not (ROOT / f"{name}.pth").is_symlink()]}


def _run(command: Path, model: Path, source: Path, target: Path, rate: int, frames: int) -> np.ndarray:
    env = {**os.environ, "TORCH_FORCE_WEIGHTS_ONLY_LOAD": "1", "HF_HUB_OFFLINE": "1",
           "TRANSFORMERS_OFFLINE": "1", "weight_root": str(model.parent)}
    args = ["/usr/bin/sandbox-exec", "-p", "(version 1) (allow default) (deny network*)", str(command),
            "infer", "-m", str(model), "-i", str(source), "-o", str(target), "-rsr", str(rate)]
    try:
        subprocess.run(args, cwd=target.parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=360)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("The configured offline RVC engine could not convert this recording.") from error
    if not target.is_file() or target.is_symlink() or target.stat().st_size > 64 * 1024**2:
        raise ValueError("The RVC engine did not return a local WAV within the delivery limit.")
    with sf.SoundFile(target) as converted:
        if converted.format != "WAV" or converted.channels != 1 or not 8000 <= converted.samplerate <= 96000:
            raise ValueError("The RVC engine must return mono PCM WAV.")
        if abs(converted.frames / converted.samplerate - frames / rate) > 0.1:
            raise ValueError("The RVC voice exceeds the 100 ms source alignment tolerance.")
        value = converted.read(dtype="float32")
        native_rate = converted.samplerate
    if not np.isfinite(value).all() or not value.size or not np.any(value):
        raise ValueError("The RVC engine returned silent or invalid samples.")
    if native_rate != rate:
        divisor = gcd(rate, native_rate)
        value = resample_poly(value, rate // divisor, native_rate // divisor)
    return np.pad(value, (0, max(0, frames - len(value))))[:frames]


def convert_asset(project_id: str, asset_id: str, body: Conversion, progress) -> dict:
    command = executable()
    if command is None:
        raise ValueError("Configure the optional local RVC Project CLI to enable voice conversion.")
    registry = _registered()
    names = [body.model, body.second_model] if body.second_model else [body.model]
    models = [ROOT / f"{identity}.pth" for identity in names]
    if any(not model.is_file() or model.is_symlink() or model.stat().st_size > 256 * 1024**2
           or sha256_file(model) != registry.get(name) for name, model in zip(names, models, strict=True)):
        raise ValueError("A selected target is missing or does not match the SHA-256 registered on this Mac.")
    asset = studio.read_asset(project_id, asset_id)
    if not 0.25 <= asset["duration"] <= 120:
        raise ValueError("Convert one isolated spoken recording between 0.25 seconds and two minutes.")
    original, source = studio.available_paths(project_id, asset)
    if sha256_file(original) != asset["sha256"] or sha256_file(source) != asset["pcm_sha256"]:
        raise ValueError("The recording no longer matches the imported source.")
    samples, rate = sf.read(source, dtype="float32", always_2d=True)
    with TemporaryDirectory(prefix=".voice-conversion-", dir=studio.project_path(project_id)) as temporary:
        root = Path(temporary)
        input_path = root / "input.wav"
        sf.write(input_path, samples.mean(axis=1), rate, subtype="PCM_16")
        outputs = []
        for index, model in enumerate(models, 1):
            outputs.append(_run(command, model, input_path, root / f"target-{index}.wav", rate, len(samples)))
            progress(0.8 * index / len(models))
        if any(sha256_file(model) != registry[name] for name, model in zip(names, models, strict=True)):
            raise ValueError("An RVC target changed during inference.")
        voice = outputs[0] if len(outputs) == 1 else outputs[0] * (1 - body.mix) + outputs[1] * body.mix
        generated = root / "voice.wav"
        sf.write(generated, np.clip(voice, -1, 1), rate, subtype="PCM_24")
        suffix = "RVC voice" if len(outputs) == 1 else "RVC output blend"
        with generated.open("rb") as stream:
            item = studio.import_asset(project_id, f"{Path(asset['name']).stem[:125]} - {suffix}.wav", stream)
    return {"asset": item, "source_sha256": asset["sha256"], "targets": [{"id": name, "sha256": registry[name]} for name in names],
            "second_mix": body.mix if len(outputs) == 2 else None, "frames": len(samples), "sample_rate": rate,
            "engine": "rvc-project-cli", "permission_confirmed": True}
