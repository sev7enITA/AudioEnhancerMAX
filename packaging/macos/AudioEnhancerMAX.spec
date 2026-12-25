# -*- mode: python ; coding: utf-8 -*-

import os
import re
import runpy
import subprocess
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata


ROOT = Path(SPEC).resolve().parents[2]
runpy.run_path(str(ROOT / "scripts" / "check_academy.py"))["validate"](ROOT)
RELEASE = runpy.run_path(str(ROOT / "app" / "release.py"))
VERSION = os.getenv("AEMAX_MARKETING_VERSION", RELEASE["APP_VERSION"])
BUILD_NUMBER = os.getenv("AEMAX_BUILD_NUMBER", RELEASE["APP_BUILD"])
APP_NAME = RELEASE["APP_NAME"]
source_fields = {}
if (ROOT / ".git").exists():
    try:
        status = subprocess.run(
            ["git", "-C", str(ROOT), "status", "--porcelain=v2", "--branch", "--untracked-files=normal"],
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}, check=True,
            capture_output=True, text=True, timeout=15,
        ).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        status = []
    commit = next((line.removeprefix("# branch.oid ") for line in status if line.startswith("# branch.oid ")), "")
    if re.fullmatch(r"[a-f0-9]{40}", commit):
        source_fields = {
            "AEMAXSourceRevision": commit,
            "AEMAXSourceState": "with-changes" if any(not line.startswith("#") for line in status) else "clean",
        }

DISTRIBUTION = os.getenv("AEMAX_DISTRIBUTION", "direct")
if DISTRIBUTION not in {"direct", "app-store"}:
    raise SystemExit(f"Unknown distribution channel: {DISTRIBUTION}")
ICON = ROOT / "packaging" / "macos" / "AudioEnhancerMAX.icns"
WHISPER_MODEL_DIR = os.getenv("AEMAX_WHISPER_MODEL_DIR")
if WHISPER_MODEL_DIR:
    WHISPER_MODEL_DIR = Path(WHISPER_MODEL_DIR)
else:
    cache = Path(os.getenv("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    model_cache = cache / "huggingface" / "hub" / "models--Systran--faster-whisper-medium"
    ref = model_cache / "refs" / "main"
    WHISPER_MODEL_DIR = model_cache / "snapshots" / ref.read_text().strip() if ref.is_file() else model_cache
LICENSE_DIR = Path(os.getenv("AEMAX_LICENSE_DIR", ""))

datas = [
    (str(ROOT / "frontend"), "frontend"),
    (str(ROOT / "presets"), "presets"),
    (str(ROOT / "app" / "resources" / "c2pa"), "app/resources/c2pa"),
    (str(ROOT / "packaging" / "macos" / "PrivacyInfo.xcprivacy"), "."),
    (str(ROOT / "packaging" / "macos" / "THIRD_PARTY_NOTICES.md"), "."),
    (str(ROOT / "packaging" / "macos" / "licenses" / "c2pa"), "licenses/c2pa"),
]
datas.extend(collect_data_files("faster_whisper", includes=["assets/*.onnx"]))
datas.extend(copy_metadata("faster-whisper"))
datas.extend(copy_metadata("pyloudnorm"))
required_model_files = {"config.json", "model.bin", "tokenizer.json", "vocabulary.txt"}
missing_model_files = sorted(name for name in required_model_files if not (WHISPER_MODEL_DIR / name).is_file())
if missing_model_files:
    raise SystemExit("Set AEMAX_WHISPER_MODEL_DIR to the local Whisper Medium snapshot. Missing: "
                     + ", ".join(missing_model_files))
datas.append((str(WHISPER_MODEL_DIR), "models/faster-whisper-medium"))
binaries = collect_dynamic_libs("c2pa")
if DISTRIBUTION == "direct":
    conversation_root = Path(os.getenv("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    conversation_snapshot = (conversation_root / "huggingface" / "hub" /
                             "models--Systran--faster-whisper-base" / "snapshots" /
                             "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66")
    conversation_dir = Path(os.getenv("AEMAX_CONVERSATION_MODEL_DIR", str(conversation_snapshot)))
    missing_conversation_files = sorted(name for name in required_model_files if not (conversation_dir / name).is_file())
    if missing_conversation_files:
        raise SystemExit("Set AEMAX_CONVERSATION_MODEL_DIR to the local Dialogue Whisper Base snapshot. Missing: "
                         + ", ".join(missing_conversation_files))
    datas.append((str(conversation_dir), "models/faster-whisper-base"))
    datas.extend([
        (str(ROOT / "app" / "resources" / "expressive" / "assets.json"), "app/resources/expressive"),
        (str(ROOT / "app" / "resources" / "expressive" / "worker.py"), "app/resources/expressive"),
        (str(ROOT / "app" / "resources" / "expressive" / "paola"), "app/resources/expressive/paola"),
    ])
    datas.extend(copy_metadata("asn1crypto"))
    datas.extend(copy_metadata("qrcode"))
    for program in ("IPASpeech", "SceneTranslation", "DialogueConversation"):
        executable = Path(workpath) / f"AudioEnhancerMAX-{program}"
        swift_flags = ["-parse-as-library"] if program != "IPASpeech" else []
        subprocess.run([
            "/usr/bin/xcrun", "swiftc", *swift_flags, "-O", "-target", "arm64-apple-macos13.0",
            str(ROOT / "packaging" / "macos" / "speech" / f"{program}.swift"), "-o", str(executable),
        ], check=True)
        binaries.append((str(executable), "app/resources/speech"))

if DISTRIBUTION == "app-store":
    required_licenses = {
        "PyAV-LICENSE.txt",
        "COPYING.LGPLv3",
        "Faster-Whisper-LICENSE.txt",
        "Whisper-Medium-LICENSE.txt",
    }
    if not LICENSE_DIR.is_dir():
        raise SystemExit(f"License staging directory not found: {LICENSE_DIR}")
    missing_licenses = sorted(name for name in required_licenses if not (LICENSE_DIR / name).is_file())
    if missing_licenses:
        raise SystemExit("Incomplete license staging directory: " + ", ".join(missing_licenses))
    datas.append((str(LICENSE_DIR), "licenses"))

hiddenimports = []
for package in ("uvicorn", "backports", "app", "desktop"):
    hiddenimports.extend(collect_submodules(package))
hiddenimports.extend(["AppKit", "Cocoa", "Foundation", "WebKit", "objc", "Quartz", "Quartz.PDFKit"])
if DISTRIBUTION == "direct":
    hiddenimports.append("Security")
speaker_pilot = DISTRIBUTION == "direct" and os.getenv("AEMAX_STUDIO_SPEAKER_PILOT") == "1"
if speaker_pilot:
    hiddenimports.extend(collect_submodules("sherpa_onnx"))
    binaries.extend(collect_dynamic_libs("sherpa_onnx"))
    datas.extend(copy_metadata("sherpa-onnx"))


excluded_packages = ["tkinter", "pytest", "librosa", "numba", "llvmlite", "TTS"]
if not speaker_pilot:
    excluded_packages.append("sherpa_onnx")
if DISTRIBUTION == "app-store":
    excluded_packages.extend([
        "audiosr", "demucs", "df", "kokoro", "pyannote", "torch", "torchaudio"
    ])

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excluded_packages,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AudioEnhancerMAX",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    argv_emulation=False,
    target_arch="arm64",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AudioEnhancerMAX",
)

app = BUNDLE(
    coll,
    name=APP_NAME + ".app",
    icon=str(ICON),
    bundle_identifier=RELEASE["BUNDLE_IDENTIFIER"],
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": APP_NAME,
        "CFBundleName": APP_NAME,
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": BUILD_NUMBER,
        "LSApplicationCategoryType": "public.app-category.music",
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "AudioEnhancerMAX accesses the microphone to list audio devices when you request device names, and to capture audio for Studio recordings, dictation and Dialogue voice sessions. Processing happens locally.",
        "NSLocalNetworkUsageDescription": "AudioEnhancerMAX uses the local network for the companion devices and trusted audio workers you choose to connect.",
        "NSBonjourServices": ["_aemax-pair._tcp", "_aemax-phone._udp"],
        "NSHumanReadableCopyright": "Copyright (c) 2026 Fabrizio Degni",
        "ITSAppUsesNonExemptEncryption": False,
        "LSMultipleInstancesProhibited": True,
        "NSQuitAlwaysKeepsWindows": False,
        "AEMAXDistribution": DISTRIBUTION,
        "AEMAXReleaseChannel": RELEASE["RELEASE_CHANNEL"],
        "AEMAXReleaseLabel": RELEASE["RELEASE_LABEL"],
        "AEMAXReleaseTag": RELEASE["RELEASE_TAG"],
        **source_fields,
    },
)
