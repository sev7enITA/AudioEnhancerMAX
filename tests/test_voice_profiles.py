import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soundfile as sf

from app.services import voice_clone_worker, voice_profile_bundle, voice_profiles


class VoiceProfileTests(unittest.TestCase):
    def _storage_patches(self, temporary: str):
        root = Path(temporary) / "profiles"
        return (
            patch.object(voice_profiles, "VOICE_PROFILES_DIR", root),
            patch.object(voice_profiles, "REGISTRY_FILE", root / "profiles.json"),
        )

    def test_named_local_profile_persists_sample_and_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "speaker.wav"
            sr = 24000
            sf.write(source, np.sin(np.arange(sr * 3) / 20).astype(np.float32) * 0.1, sr)
            storage, registry = self._storage_patches(temporary)
            with storage, registry, patch.object(
                voice_profiles,
                "clone_adapter_capabilities",
                return_value={"available": True, "backend": "f5_mlx", "execution": "local-metal"},
            ):
                created = voice_profiles.enroll_voice_profile(
                    source_path=source,
                    name="My Voice",
                    profile_id=None,
                    transcript="This is my exact reference transcript.",
                    consent_confirmed=True,
                    settings={**voice_profiles.DEFAULT_SETTINGS, "warmth": 0.7},
                )
                reference, output_sr, text, profile = voice_profiles.build_profile_reference(created["id"])

            self.assertEqual(created["name"], "My Voice")
            self.assertEqual(created["samples"], 1)
            self.assertEqual(created["settings"]["warmth"], 0.7)
            self.assertEqual(output_sr, sr)
            self.assertGreater(len(reference), sr * 2)
            self.assertIn("exact reference", text)
            self.assertEqual(profile["id"], created["id"])

    def test_portable_reference_requires_new_consent_and_preserves_samples(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "reference.wav"
            sf.write(source, np.sin(np.arange(72000) / 20) * 0.1, 24000)
            storage, registry = self._storage_patches(temporary)
            with storage, registry, patch.object(voice_profiles, "clone_adapter_capabilities", return_value={}):
                original = voice_profiles.enroll_voice_profile(
                    source_path=source, name="Portable voice", profile_id=None,
                    transcript="Reference text", consent_confirmed=True,
                    settings={**voice_profiles.DEFAULT_SETTINGS, "warmth": 0.7},
                )
                bundle = voice_profile_bundle.export(original["id"])
                with self.assertRaisesRegex(ValueError, "permission"):
                    voice_profile_bundle.import_profile(bundle, False)
                restored = voice_profile_bundle.import_profile(bundle, True)
                self.assertNotEqual(restored["id"], original["id"])
                self.assertEqual(restored["settings"], original["settings"])
                self.assertEqual(voice_profile_bundle.export(restored["id"]), bundle)
                voice_profiles.revoke_voice_profile(original["id"])
                with self.assertRaisesRegex(ValueError, "current permission"):
                    voice_profile_bundle.export(original["id"])

    def test_makemyvoice_profiles_are_linked_without_copying_voice_audio(self):
        with tempfile.TemporaryDirectory() as temporary:
            mmv = Path(temporary) / "MakeMyVoice"
            bank = mmv / "data" / "voicebank" / "fabfab"
            bank.mkdir(parents=True)
            (mmv / "data" / "voicebank" / "profiles.json").write_text(json.dumps({
                "active": "fabfab",
                "names": {"fabfab": "FabFab"},
            }))
            (bank / "index.json").write_text(json.dumps({
                "entries": [{"file": "clip.wav", "text": "hello", "duration": 7.5}],
            }))
            storage, registry = self._storage_patches(temporary)
            with storage, registry, patch.object(voice_profiles, "MAKEMYVOICE_ROOT", mmv), patch.object(
                voice_profiles,
                "clone_adapter_capabilities",
                return_value={
                    "available": True,
                    "backend": "future_engine",
                    "version": "9.0",
                    "execution": "local-metal",
                    "adapter": "makemyvoice-subprocess-v1",
                },
            ):
                result = voice_profiles.list_voice_profiles()

            self.assertEqual(len(result["profiles"]), 1)
            linked = result["profiles"][0]
            self.assertEqual(linked["id"], "mmv_fabfab")
            self.assertEqual(linked["engine"], "future_engine")
            self.assertEqual(linked["seconds"], 7.5)
            self.assertTrue(linked["available"])

    def test_synthesis_adapter_uses_private_job_files(self):
        sr = 24000
        samples = np.zeros(480, dtype=np.float32)
        cloner = SimpleNamespace(
            sample_rate=sr,
            name="test-engine",
            synthesize=lambda *_args, **_kwargs: samples,
            close=lambda: None,
        )
        config = SimpleNamespace(tts=SimpleNamespace(
            backend="local", model="test-model", steps=1,
            external_commands={}, external_timeout_seconds=1,
        ))
        runtime_modules = {
            "makemyvoice.audio": SimpleNamespace(io=SimpleNamespace()),
            "makemyvoice.tts.base": SimpleNamespace(build=lambda *_args, **_kwargs: cloner),
        }
        with tempfile.TemporaryDirectory() as temporary:
            storage = Path(temporary)
            capability = {"available": True, "backend": cloner.name}

            def run_worker(command, **_kwargs):
                job_id = command[command.index("--job-id") + 1]
                request = json.loads((storage / job_id / "request.json").read_text(encoding="utf-8"))
                self.assertEqual(set(request), {"text", "reference_text", "speed", "source_profile_id"})
                voice_clone_worker.synthesize(job_id, storage)
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with (
                patch.object(voice_profiles, "VOICE_PROFILES_DIR", storage),
                patch.object(voice_profiles, "MAKEMYVOICE_ROOT", storage),
                patch.object(voice_profiles, "clone_adapter_capabilities", return_value=capability),
                patch.object(voice_profiles, "build_profile_reference",
                             return_value=(samples, sr, "Reference", {"name": "Local profile"})),
                patch.object(voice_profiles, "get_voice_profile", return_value={"id": "local", "name": "Local profile"}),
                patch.object(voice_profiles.subprocess, "run", side_effect=run_worker),
                patch.object(voice_clone_worker, "VOICE_PROFILES_DIR", storage),
                patch.object(voice_clone_worker, "_load_runtime", return_value=(config, "1.0")),
                patch.dict(sys.modules, runtime_modules),
            ):
                audio, output_sr, metadata = voice_profiles.synthesize_voice_profile("Test", "local")
            self.assertEqual(len(audio), len(samples))
            self.assertEqual(output_sr, sr)
            self.assertEqual(metadata["engine"], cloner.name)
            self.assertEqual(list(storage.iterdir()), [])

    def test_revoked_consent_blocks_future_voice_reference(self):
        with tempfile.TemporaryDirectory() as temporary, (
            patch.object(voice_profiles, "REGISTRY_FILE", Path(temporary) / "profiles.json")
        ), patch.object(voice_profiles, "_sync_makemyvoice_profiles", return_value=False):
            voice_profiles._save_registry({"profiles": {"local": {"id": "local", "name": "Local voice"}}})
            receipt = voice_profiles.revoke_voice_profile("local")
            self.assertTrue(receipt["revoked_at"])
            self.assertEqual(voice_profiles.revoke_voice_profile("local"), receipt)
            with self.assertRaisesRegex(ValueError, "Consent was withdrawn"):
                voice_profiles.build_profile_reference("local")

    def test_enrollment_requires_voice_owner_consent(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "speaker.wav"
            sf.write(source, np.zeros(24000 * 3, dtype=np.float32), 24000)
            with self.assertRaisesRegex(ValueError, "consent"):
                voice_profiles.enroll_voice_profile(
                    source_path=source,
                    name="No consent",
                    profile_id=None,
                    transcript="A transcript.",
                    consent_confirmed=False,
                    settings=dict(voice_profiles.DEFAULT_SETTINGS),
                )


if __name__ == "__main__":
    unittest.main()
