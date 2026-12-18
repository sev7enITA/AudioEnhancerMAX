"""Local speech recognition, context generation and voice synthesis for Dialogue."""
import asyncio
from functools import lru_cache
import json
from pathlib import Path
import platform
import re
import subprocess

import numpy as np
from scipy.signal import resample_poly

from app.config import BUNDLED_WHISPER_MODEL_FILES, RESOURCE_DIR
from app.services import dialogue, ipa_voice
from app.services.artifact_store import sha256_file
from app.services.runtime_settings import offline_profile_active

HELPER = "AudioEnhancerMAX-DialogueConversation"
VOICE_IDS = {"it": "macos-ipa_it_alice", "en": "macos-ipa_en_samantha"}
ENVELOPE = "aemax.voice-conversation.prompt.v1"
ASR_NAME = "faster-whisper-base"
ASR_REVISION = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
ASR_WEIGHTS = "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"
SENTENCE = re.compile(r"[.!?]+[”’\"]?(?=\s+\S)")


class ConversationUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def asr_resources():
    from faster_whisper import WhisperModel
    from huggingface_hub import hf_hub_download

    folder = RESOURCE_DIR / "models" / ASR_NAME
    if not all((folder / name).is_file() for name in BUNDLED_WHISPER_MODEL_FILES):
        folder = Path(hf_hub_download("Systran/faster-whisper-base", "model.bin",
                                    revision=ASR_REVISION, local_files_only=True)).parent
    weights = sha256_file(folder / "model.bin")
    if weights != ASR_WEIGHTS:
        raise ValueError("Unexpected local Whisper weights.")
    model = WhisperModel(str(folder), device="cpu", compute_type="int8", cpu_threads=4,
                         num_workers=2, local_files_only=True)
    return model, {"engine": ASR_NAME, "execution": "local-cpu-int8",
                   "source": "Systran/faster-whisper-base", "revision": ASR_REVISION,
                   "weights_sha256": weights}


def availability() -> dict:
    if offline_profile_active():
        return {"available": False, "reason": "The strict Offline launch profile disables the macOS speech helpers."}
    executable = ipa_voice.offline_helper(HELPER)
    if executable is None:
        return {"available": False, "reason": "Voice conversation needs a supported macOS direct build."}
    try:
        process = subprocess.run([*ipa_voice._SANDBOX, str(executable), "--status"],
                                 timeout=5, capture_output=True, check=True)
        if json.loads(process.stdout).get("state") == "available":
            return {"available": True, "languages": ["it", "en"]}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"available": False, "reason": "The on-device Apple language model needs to be available in macOS."}


def prepare(language: str) -> dict:
    status = availability()
    if not status["available"]:
        raise ConversationUnavailable(status["reason"])
    if VOICE_IDS[language] not in {voice["id"] for voice in ipa_voice.available_voices()}:
        raise ConversationUnavailable("Install a compact macOS speech voice for the selected language.")
    try:
        _, asr = asr_resources()
    except Exception as error:
        raise ConversationUnavailable("The installed local Whisper model is unavailable.") from error
    return {
        "asr": asr,
        "reply": {"engine": "apple-system-language-model", "execution": "on-device",
                  "os_version": platform.mac_ver()[0], "prompt": ENVELOPE},
        "voice": {"engine": ipa_voice.ENGINE, "voice_id": VOICE_IDS[language]},
    }


def recognize(pcm: bytes, language: str) -> str:
    model, _ = asr_resources()
    signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    audio = resample_poly(signal, 2, 3)
    segments, _ = model.transcribe(audio, language=language, beam_size=1, condition_on_previous_text=False,
                                   vad_filter=False, without_timestamps=True, temperature=0)
    return " ".join(segment.text.strip() for segment in segments if segment.no_speech_prob < 0.75).strip()[:1000]


def prompt(notes: str, history: list[dict]) -> str:
    return json.dumps({"session_notes": notes, "conversation": history}, ensure_ascii=False, separators=(",", ":"))


async def response_sentences(language: str, context: str):
    executable = ipa_voice.offline_helper(HELPER)
    if executable is None:
        raise ConversationUnavailable("The on-device language model is unavailable.")
    process = await asyncio.create_subprocess_exec(
        *ipa_voice._SANDBOX, str(executable), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    written = ""
    text = ""
    try:
        process.stdin.write(json.dumps({"language": language, "context": context}, ensure_ascii=False).encode())
        await process.stdin.drain()
        process.stdin.close()
        async with asyncio.timeout(25):
            while line := await process.stdout.readline():
                packet = json.loads(line)
                if "error" in packet:
                    raise ConversationUnavailable(packet["error"])
                text = packet["text"][:600]
                if not text.startswith(written):
                    raise ConversationUnavailable("The local reply changed after audio had started.")
                remaining = text[len(written):]
                while boundary := SENTENCE.search(remaining):
                    part = remaining[:boundary.end()]
                    if part.strip():
                        yield part.strip()
                    written += part
                    remaining = text[len(written):]
            if await process.wait():
                raise ConversationUnavailable("The local reply could not finish.")
        if remaining := text[len(written):].strip():
            yield remaining
        if not text.strip():
            raise ConversationUnavailable("The local model did not return a spoken reply.")
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


def speak(text: str, language: str):
    audio, rate, voice = ipa_voice.synthesize(text, VOICE_IDS[language], "neutral")
    frames = dialogue._pcm(audio, rate)
    return frames.astype("<i2", copy=False).tobytes(), voice
