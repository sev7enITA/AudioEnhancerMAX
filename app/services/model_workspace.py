"""Inventory of the app's curated local voice and transcription packs."""

from importlib.util import find_spec
import shutil

from app.config import APP_STORE_MODE, BUNDLED_WHISPER_MODEL_DIR, DATA_DIR, bundled_whisper_model_available
from app.services import expressive_setup, expressive_voice, studio_speaker_models, studio_stems


def inventory(verify: bool = False) -> dict:
    setup = expressive_setup.status()
    voice = expressive_voice.manifest()
    speaker_files = []
    for use, (name, digest) in studio_speaker_models.MODELS.items():
        path = studio_speaker_models.MODEL_ROOT / name
        installed = path.is_file() and not path.is_symlink()
        integrity = "missing"
        if installed:
            integrity = "present"
            if verify:
                integrity = "verified" if studio_speaker_models.model_path(use) else "changed"
        speaker_files.append({"name": name, "use": use, "sha256": digest, "integrity": integrity})
    bundled = bundled_whisper_model_available()
    size = sum(path.stat().st_size for path in BUNDLED_WHISPER_MODEL_DIR.glob("*") if path.is_file()) if bundled else 0
    return {"distribution": "Mac App Store" if APP_STORE_MODE else "Direct Mac / source",
            "free_bytes": shutil.disk_usage(DATA_DIR).free,
            "packs": [
                {"id": "whisper", "name": "Whisper Medium", "use": "Transcription and speech quality checks",
                 "state": "bundled" if bundled else "local cache required", "bytes": size,
                 "license": "MIT model", "source": "https://huggingface.co/Systran/faster-whisper-medium",
                 "runtime": "CTranslate2, CPU"},
                {"id": "qwen-voice", "name": "Qwen3 VoiceDesign", "use": "Expressive synthesis and voice design",
                 "state": setup["state"], "bytes": setup["download_bytes"], "detail": setup.get("detail"),
                 "license": "Model and runtime notices apply", "source": "https://huggingface.co/" + voice["model"],
                 "revision": voice["revision"], "runtime": f"Apple Silicon, macOS {voice['min_macos']}+",
                 "setup": not APP_STORE_MODE},
                {"id": "qwen-base", "name": "Qwen3 Base", "use": "Reuse an auditioned synthetic voice",
                 "state": "present" if expressive_voice.paola_model_dir() else "local model required",
                 "license": "Model and runtime notices apply", "source": "https://huggingface.co/" + expressive_voice.PAOLA_MODEL,
                 "runtime": "Apple Silicon, local Metal", "revision": expressive_voice.PAOLA_REVISION},
                {"id": "studio-stems", "name": "UVR Source Separation", "use": "Voice and background stems from existing media",
                 "state": "ready" if studio_stems.available(verify) else "local model required",
                 "bytes": studio_stems.MODEL["bytes"], "license": "Third-party model terms apply",
                 "source": studio_stems.MODEL_SOURCE, "runtime": "CPU, sherpa-onnx",
                 "install_stems": not APP_STORE_MODE and find_spec("sherpa_onnx") is not None},
                {"id": "speaker", "name": "Studio Speaker Analysis", "use": "Speaker turns and overlapping speech",
                 "state": "runtime present" if find_spec("sherpa_onnx") else "optional runtime required",
                 "license": "Terms vary by component", "runtime": "CPU, sherpa-onnx and ONNX Runtime",
                 "source": "https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.2.74-dev.2/docs/studio-speaker-analysis-pilot.md",
                 "files": speaker_files},
            ]}
