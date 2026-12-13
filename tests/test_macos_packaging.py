import unittest
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


class MacOSPackagingTests(unittest.TestCase):
    def test_app_store_runtime_has_no_jit_dependencies(self):
        requirements = (
            ROOT / "packaging/macos/requirements-runtime-app-store.txt"
        ).read_text().lower()
        for forbidden in ("librosa", "numba", "llvmlite"):
            self.assertNotIn(forbidden, requirements)
        package_lines = {
            line.strip().lower()
            for line in requirements.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        self.assertFalse(any(line.startswith("tts==") for line in package_lines))

    def test_spec_excludes_jit_dependencies(self):
        spec = (ROOT / "packaging/macos/AudioEnhancerMAX.spec").read_text()
        for forbidden in ("librosa", "numba", "llvmlite"):
            self.assertIn(f'"{forbidden}"', spec)

    def test_preflight_does_not_require_removed_jit_or_ml_engines(self):
        from app.services.preflight import CORE_MODULES

        self.assertNotIn("librosa", CORE_MODULES)
        self.assertNotIn("torch", CORE_MODULES)

    def test_preflight_explains_pytorch_is_optional_in_both_editions(self):
        from app.services.preflight import _mps_check

        for store_mode in (False, True):
            with (
                self.subTest(store=store_mode),
                patch("app.services.preflight.APP_STORE_MODE", store_mode),
                patch.dict(sys.modules, {"torch": None}),
            ):
                result = _mps_check()
                self.assertEqual(result["status"], "pass")
                self.assertFalse(result["required"])
                self.assertIn("does not include PyTorch", result["detail"])

    def test_preflight_distinguishes_mps_runtime_states(self):
        from app.services.preflight import _mps_check

        for built, available, status, detail in (
            (False, False, "warning", "built without the MPS backend"),
            (True, False, "warning", "cannot access it in this session"),
            (True, True, "pass", "can access the GPU"),
        ):
            backend = SimpleNamespace(is_built=lambda: built, is_available=lambda: available)
            torch = SimpleNamespace(backends=SimpleNamespace(mps=backend))
            with self.subTest(built=built, available=available), patch.dict(sys.modules, {"torch": torch}):
                result = _mps_check()
                self.assertEqual(result["status"], status)
                self.assertIn(detail, result["detail"])

    def test_app_store_entitlements_do_not_allow_unsigned_executable_memory(self):
        entitlements = (
            ROOT / "packaging/macos/app-store-entitlements.plist"
        ).read_text()
        self.assertNotIn("allow-unsigned-executable-memory", entitlements)
        self.assertNotIn("allow-jit", entitlements)

    def test_app_store_build_uses_current_release_identity(self):
        script = (ROOT / "scripts/build_macos_app_store.sh").read_text()
        self.assertIn('release["APP_VERSION"], release["APP_BUILD"]', script)
        self.assertIn('AEMAX_BUILD_NUMBER:-${RELEASE_BUILD}', script)

    def test_app_store_build_requires_distribution_profile(self):
        script = (ROOT / "scripts/build_macos_app_store.sh").read_text()
        self.assertIn("Mac App Store provisioning profile not found", script)
        self.assertNotIn("not embedded (no restricted entitlements)", script)

    def test_direct_build_uses_current_build_number(self):
        script = (ROOT / "scripts/build_macos_app.sh").read_text()
        self.assertIn('runpy.run_path(sys.argv[1])["APP_BUILD"]', script)
        self.assertIn('runpy.run_path(sys.argv[1])["APP_VERSION"]', script)
        self.assertIn('runpy.run_path(sys.argv[1])["RELEASE_TAG"]', script)
        self.assertIn('"AEMAXReleaseChannel": release["RELEASE_CHANNEL"]', script)

    def test_direct_build_uses_jit_free_runtime(self):
        script = (ROOT / "scripts/build_macos_app.sh").read_text()
        self.assertIn("requirements-runtime-direct.txt", script)
        direct_requirements = (
            ROOT / "packaging/macos/requirements-runtime-direct.txt"
        ).read_text()
        self.assertIn("requirements-runtime-app-store.txt", direct_requirements)


if __name__ == "__main__":
    unittest.main()
