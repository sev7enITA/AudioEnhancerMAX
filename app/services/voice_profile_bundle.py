"""Portable consenting local reference profiles; no execution or model payloads."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_STORED, BadZipFile, ZipFile

import soundfile as sf

from app.models.schemas import VoiceProfileSettings
from app.services import voice_profiles

SCHEMA = "aemax.voice-profile.v1"
MAX_BYTES = 16 * 1024**2
MAX_SAMPLES = 12
MAX_AUDIO = 2 * 1024**2
SAMPLE = re.compile(r"sample_[0-9a-f]{12}\.wav")


def export(profile_id: str) -> bytes:
    profile = voice_profiles.get_voice_profile(profile_id, internal=True)
    if profile.get("revoked_at") or not profile.get("consent_confirmed"):
        raise ValueError("Export requires current permission for the saved voice reference.")
    if profile.get("source") != "audioenhancer":
        raise ValueError("Export this externally managed reference from MakeMyVoice.")
    samples = profile.get("samples", [])
    if not 1 <= len(samples) <= MAX_SAMPLES:
        raise ValueError(f"A portable profile supports between 1 and {MAX_SAMPLES} saved reference clips.")
    result = BytesIO()
    root = voice_profiles.VOICE_PROFILES_DIR / profile_id / "samples"
    with ZipFile(result, "w", compression=ZIP_STORED) as archive:
        entries = []
        for sample in samples:
            name = sample["file"]
            if not SAMPLE.fullmatch(name):
                raise ValueError("The local voice profile contains an invalid reference name.")
            path = root / name
            if path.is_symlink() or path.stat().st_size > MAX_AUDIO:
                raise ValueError("Could not include a verified local reference clip.")
            with path.open("rb") as stream:
                data = stream.read(MAX_AUDIO + 1)
            if len(data) > MAX_AUDIO:
                raise ValueError("Reference clip exceeds the portable size limit.")
            archive.writestr(name, data)
            entries.append({"file": name, "sha256": sha256(data).hexdigest(), "text": sample["text"]})
        archive.writestr("voice.json", json.dumps({"schema": SCHEMA, "name": profile["name"],
                         "settings": profile["settings"], "samples": entries}, ensure_ascii=False))
    if result.tell() > MAX_BYTES:
        raise ValueError("The portable voice profile exceeds 16 MB.")
    return result.getvalue()


def import_profile(data: bytes, permission: bool) -> dict:
    if not permission or not data or len(data) > MAX_BYTES:
        raise ValueError("Use a bundle up to 16 MB and confirm you have permission to reuse the voice.")
    try:
        with ZipFile(BytesIO(data), "r") as archive:
            files = archive.infolist()
            if not 2 <= len(files) <= MAX_SAMPLES + 1 or len({item.filename for item in files}) != len(files):
                raise ValueError("The voice bundle member list is invalid.")
            if sum(item.file_size for item in files) > MAX_BYTES or any(item.file_size > MAX_AUDIO for item in files):
                raise ValueError("The expanded voice bundle exceeds the local size limit.")
            manifest = archive.getinfo("voice.json")
            if manifest.file_size > 64 * 1024:
                raise ValueError("The voice bundle manifest is too large.")
            profile = json.loads(archive.read(manifest))
            entries = profile["samples"]
            name = profile["name"].strip()
            if (profile["schema"] != SCHEMA or not 1 <= len(name) <= 80 or len(entries) != len(files) - 1
                    or {item["file"] for item in entries} != set(archive.namelist()) - {"voice.json"}):
                raise ValueError("The voice bundle manifest is invalid.")
            settings = VoiceProfileSettings.model_validate(profile["settings"]).model_dump(mode="json")
            identity = "voice_" + uuid4().hex
            repo = voice_profiles.VOICE_PROFILES_DIR
            repo.mkdir(parents=True, mode=0o700, exist_ok=True)
            with TemporaryDirectory(prefix=".profile-import-", dir=repo) as temporary:
                stage = Path(temporary) / identity
                (stage / "samples").mkdir(parents=True, mode=0o700)
                samples = []
                for entry in entries:
                    filename = entry["file"]
                    transcript = entry["text"].strip()
                    if not SAMPLE.fullmatch(filename) or not 1 <= len(transcript) <= 2000:
                        raise ValueError("A voice reference has an invalid name or transcript.")
                    wave = archive.read(filename)
                    if sha256(wave).hexdigest() != entry["sha256"]:
                        raise ValueError("A voice reference differs from its manifest.")
                    with sf.SoundFile(BytesIO(wave)) as clip:
                        if (clip.format != "WAV" or clip.subtype != "PCM_16" or clip.channels != 1
                                or clip.samplerate != 24000 or not 48000 <= len(clip) <= 720000):
                            raise ValueError("Each reference must be 2–30 seconds of mono PCM WAV at 24 kHz.")
                        waveform = clip.read(dtype="float32")
                    (stage / "samples" / filename).write_bytes(wave)
                    stamp = voice_profiles._now()
                    samples.append({"id": filename.removeprefix("sample_").removesuffix(".wav"), "file": filename,
                                    "text": transcript, "duration": round(len(waveform) / 24000, 3),
                                    "quality": voice_profiles._sample_quality(waveform), "added_at": stamp})
                with voice_profiles._registry_lock:
                    registry = voice_profiles._load_registry()
                    registry["profiles"][identity] = {"id": identity, "name": name, "source": "audioenhancer",
                        "created_at": stamp, "updated_at": stamp, "consent_confirmed": True, "settings": settings,
                        "samples": samples, "imported_bundle_sha256": sha256(data).hexdigest()}
                    # If the registry write fails, keep cleanup local to this temporary directory.
                    final = repo / identity
                    stage.replace(final)
                    try:
                        voice_profiles._save_registry(registry)
                    except OSError:
                        final.replace(stage)
                        raise
    except (BadZipFile, KeyError, TypeError, AttributeError, RuntimeError) as error:
        raise ValueError("The portable voice profile could not be verified.") from error
    return voice_profiles.get_voice_profile(identity)
