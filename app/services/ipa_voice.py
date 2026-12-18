"""Render attributed IPA with installed compact Apple voices on the local Mac."""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

import soundfile as sf

from app.config import APP_STORE_MODE, RESOURCE_DIR
from app.services import dialogue_pronunciation
from app.services.tts import LocalSpeechUnavailable, _apply_warmth

ENGINE = "macos-ipa"
_HELPER_NAME = "AudioEnhancerMAX-IPASpeech"
_SANDBOX = ("/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)")
_CATALOG = {
    "macos-ipa_it_alice": ("Alice", "it-IT", "com.apple.voice.compact.it-IT.Alice"),
    "macos-ipa_en_samantha": ("Samantha", "en-US", "com.apple.voice.compact.en-US.Samantha"),
    "macos-ipa_en_daniel": ("Daniel", "en-GB", "com.apple.voice.compact.en-GB.Daniel"),
}


def helper() -> Path | None:
    return offline_helper(_HELPER_NAME)


def offline_helper(name: str) -> Path | None:
    from app.services.runtime_settings import offline_profile_active

    # macOS cannot apply a second process sandbox. Keep the helper's deny-all
    # requirement in place, even when the main app uses a loopback-only profile.
    if (sys.platform != "darwin" or APP_STORE_MODE or offline_profile_active()
            or not os.access(_SANDBOX[0], os.X_OK)):
        return None
    if getattr(sys, "frozen", False):
        path = RESOURCE_DIR / "app" / "resources" / "speech" / name
    else:
        path = RESOURCE_DIR / "build" / "macos-ipa" / name
    return path if path.is_file() and os.access(path, os.X_OK) else None


def is_ipa_voice(voice_id: str) -> bool:
    return voice_id in _CATALOG


def language_for(voice_id: str, requested: str) -> str:
    choice = _CATALOG.get(voice_id)
    if choice is None:
        return requested
    expected = choice[1].lower()
    language = requested.lower().replace("_", "-")
    if language not in (expected, expected.split("-")[0]):
        raise ValueError(f"Choose a {choice[1]} language setting for this IPA voice.")
    return choice[1]


def available_voices() -> list[dict]:
    executable = helper()
    if executable is None:
        return []
    try:
        result = subprocess.run([*_SANDBOX, str(executable), "--voices"], capture_output=True, check=True, timeout=10)
        installed = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    return [{"id": key, "name": name, "language": locale, "engine": ENGINE}
            for key, (name, locale, system) in _CATALOG.items() if system in installed]


def synthesize(part: str | dialogue_pronunciation.AttributedSpeech, voice_id: str, style: str) -> tuple:
    executable = helper()
    if executable is None:
        raise LocalSpeechUnavailable("Use a Mac build with the local IPA speech engine.")
    name, locale, identifier = _CATALOG[voice_id]
    speech = {"text": part, "ipa": []} if isinstance(part, str) else part
    request = {"voice": identifier, **speech}
    with tempfile.TemporaryDirectory(prefix="aemax-ipa-") as directory:
        source, destination = Path(directory) / "speech.json", Path(directory) / "speech.caf"
        source.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        try:
            subprocess.run([*_SANDBOX, str(executable), str(source), str(destination)],
                           check=True, capture_output=True, timeout=100)
            audio, rate = sf.read(destination, dtype="float32")
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            raise LocalSpeechUnavailable("The installed macOS IPA voice could not complete this take.") from exc
    return _apply_warmth(audio, rate, style=style), rate, {
        "voice_id": voice_id, "voice_name": name, "language": locale, "engine": ENGINE,
        "engine_version": platform.mac_ver()[0], "execution": "local-cpu",
    }
