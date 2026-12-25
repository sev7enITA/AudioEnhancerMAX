"""Local, pinned two-stem extraction for existing Studio sources."""

from importlib.util import find_spec
from math import gcd
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.error import URLError

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from app.config import APP_STORE_MODE, DATA_DIR
from app.services import expressive_setup, project_studio as studio
from app.services.artifact_store import sha256_file

MODEL_NAME = "UVR_MDXNET_9482.onnx"
MODEL_SOURCE = "https://github.com/k2-fsa/sherpa-onnx/releases/tag/source-separation-models"
MODEL = {"url": f"https://github.com/k2-fsa/sherpa-onnx/releases/download/source-separation-models/{MODEL_NAME}",
         "path": MODEL_NAME, "bytes": 29704738,
         "sha256": "9d78f8566fa8198065214ab628be1de966a500c57786695aa4b13e2b27a7727d"}
ROOT = DATA_DIR / "models" / "studio-stems"
INSTALL = Lock()


def available(verify: bool = False) -> bool:
    if APP_STORE_MODE or find_spec("sherpa_onnx") is None:
        return False
    path = ROOT / MODEL_NAME
    return (path.is_file() and not path.is_symlink() and path.stat().st_size == MODEL["bytes"]
            and (not verify or sha256_file(path) == MODEL["sha256"]))


def install() -> dict:
    if APP_STORE_MODE or find_spec("sherpa_onnx") is None:
        raise ValueError("The direct Mac source-separation runtime is required.")
    if not INSTALL.acquire(blocking=False):
        raise ValueError("The source-separation model is already being downloaded.")
    try:
        expressive_setup._fetch(MODEL, ROOT / MODEL_NAME, None, lambda _: None)
    except (expressive_setup.SetupError, URLError, TimeoutError) as error:
        raise ValueError("The pinned model could not finish downloading. Retry setup to continue.") from error
    finally:
        INSTALL.release()
    return {"ready": available(verify=True), "sha256": MODEL["sha256"]}


def split_samples(audio: np.ndarray, sample_rate: int) -> tuple[np.ndarray, np.ndarray]:
    from sherpa_onnx import (OfflineSourceSeparation, OfflineSourceSeparationConfig,
                            OfflineSourceSeparationModelConfig, OfflineSourceSeparationUvrModelConfig)

    model = OfflineSourceSeparationModelConfig(
        uvr=OfflineSourceSeparationUvrModelConfig(model=str(ROOT / MODEL_NAME)), num_threads=2)
    config = OfflineSourceSeparationConfig(model=model)
    if not config.validate():
        raise ValueError("The local source-separation model could not be opened.")
    output = OfflineSourceSeparation(config).process(sample_rate=sample_rate, samples=np.ascontiguousarray(audio.T))
    if len(output.stems) != 2 or not output.sample_rate:
        raise ValueError("The source-separation engine returned incomplete stems.")
    divisor = gcd(sample_rate, output.sample_rate)
    result = []
    for stem in output.stems:
        samples = np.asarray(stem.data, dtype=np.float32).T
        if samples.ndim != 2 or samples.shape[1] not in (1, 2) or not np.isfinite(samples).all():
            raise ValueError("The source-separation engine returned invalid audio.")
        if output.sample_rate != sample_rate:
            samples = resample_poly(samples, sample_rate // divisor, output.sample_rate // divisor, axis=0)
        if abs(len(samples) - len(audio)) > sample_rate // 100:
            raise ValueError("The stem length differs from the original source clock.")
        if len(samples) < len(audio):
            samples = np.pad(samples, ((0, len(audio) - len(samples)), (0, 0)))
        samples = samples[:len(audio)]
        if audio.shape[1] == 1:
            samples = samples.mean(axis=1, keepdims=True)
        result.append(samples)
    return tuple(result)


def split_asset(project_id: str, asset_id: str, progress) -> dict:
    if not available(verify=True):
        raise ValueError("Install or repair UVR Source Separation in Settings → Local model packs.")
    asset = studio.read_asset(project_id, asset_id)
    if not 0.25 <= asset["duration"] <= 180:
        raise ValueError("Source separation supports 0.25 seconds to three minutes per asset.")
    original, source = studio.available_paths(project_id, asset)
    if sha256_file(original) != asset["sha256"] or sha256_file(source) != asset["pcm_sha256"]:
        raise ValueError("The source no longer matches the imported recording.")
    audio, rate = sf.read(source, dtype="float32", always_2d=True)
    progress(0.15)
    vocal, background = split_samples(audio, rate)
    progress(0.8)
    kind = {}
    with TemporaryDirectory(prefix=".stem-split-", dir=studio.project_path(project_id)) as temporary:
        for name, data in (("voice", vocal), ("background", background)):
            target = Path(temporary) / f"{name}.wav"
            sf.write(target, np.clip(data, -1, 1), rate, subtype="PCM_24")
        base = Path(asset["name"]).stem[:130]
        for name in ("voice", "background"):
            with (Path(temporary) / f"{name}.wav").open("rb") as stream:
                kind[name] = studio.import_asset(project_id, f"{base} - {name}.wav", stream)
    return {"stems": kind, "source_sha256": asset["sha256"], "frames": len(audio), "sample_rate": rate,
            "model_sha256": MODEL["sha256"]}
