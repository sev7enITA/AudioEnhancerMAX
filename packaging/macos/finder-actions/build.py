"""Embed and sign AudioEnhancerMAX Finder Action Extensions."""
import argparse
import plistlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
ACTIONS = {
    "inspect": ("InspectAudio", "Inspect audio"),
    "fingerprint": ("AudioFingerprint", "Audio SHA-256"),
    "verified-copy": ("VerifiedCopy", "Create Verified Copy"),
}
ACTIVATION = (
    'SUBQUERY(extensionItems, $item, SUBQUERY($item.attachments, $attachment, '
    'ANY $attachment.registeredTypeIdentifiers UTI-CONFORMS-TO "public.audio" OR '
    'ANY $attachment.registeredTypeIdentifiers == "public.file-url").@count == $item.attachments.@count).@count == 1'
)


def build(app: Path, identity: str) -> None:
    if identity != "-" and not re.fullmatch(r"[a-zA-Z0-9][^\x00-\x1f\x7f]*", identity):
        raise ValueError("Provide a certificate name, a certificate hash, or - for local QA.")
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    plugins = contents / "PlugIns"
    plugins.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="audioenhancermax-finder-") as directory:
        executable = Path(directory) / "FinderAction"
        subprocess.run([
            "xcrun", "swiftc", "-O", "-application-extension", "-target", "arm64-apple-macos13.0",
            "-Xlinker", "-e", "-Xlinker", "_NSExtensionMain", "-o", str(executable),
            str(SOURCE / "AudioFacts.swift"), str(SOURCE / "FinderAction.swift"),
            str(SOURCE / "VerifiedCopy.swift"), str(SOURCE / "CustodySigningKey.swift"),
        ], check=True)
        for action, (name, title) in ACTIONS.items():
            extension = Path(directory) / f"{name}.appex"
            extension_contents = extension / "Contents"
            (extension_contents / "MacOS").mkdir(parents=True)
            shutil.copy2(executable, extension_contents / "MacOS" / executable.name)
            info_plist = {
                "CFBundleIdentifier": f'{info["CFBundleIdentifier"]}.finder.{action}',
                "CFBundlePackageType": "XPC!",
                "CFBundleDevelopmentRegion": "en",
                "CFBundleInfoDictionaryVersion": "6.0",
                "CFBundleName": title,
                "CFBundleDisplayName": f"AudioEnhancerMAX · {title}",
                "CFBundleExecutable": executable.name,
                "CFBundleShortVersionString": info["CFBundleShortVersionString"],
                "CFBundleVersion": info["CFBundleVersion"],
                "LSMinimumSystemVersion": "13.0",
                "AEMAXFinderAction": action,
                "NSExtension": {
                    "NSExtensionPointIdentifier": "com.apple.ui-services",
                    "NSExtensionPrincipalClass": "FinderActionController",
                    "NSExtensionAttributes": {
                        "NSExtensionServiceAllowsFinderPreviewItem": True,
                        "NSExtensionServiceFinderPreviewLabel": title,
                        "NSExtensionServiceRoleType": "NSExtensionServiceRoleTypeViewer",
                        "NSExtensionActivationRule": ACTIVATION,
                    },
                },
            }
            (extension_contents / "Info.plist").write_bytes(plistlib.dumps(info_plist))
            resources = extension_contents / "Resources"
            resources.mkdir()
            (resources / "PrivacyInfo.xcprivacy").write_bytes(plistlib.dumps({
                "NSPrivacyTracking": False,
                "NSPrivacyCollectedDataTypes": [],
                "NSPrivacyAccessedAPITypes": [{
                    "NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategoryFileTimestamp",
                    "NSPrivacyAccessedAPITypeReasons": ["3B52.1"],
                }],
            }))
            entitlements = SOURCE / "entitlements.plist"
            if action == "verified-copy":
                entitlements = Path(directory) / "verified-copy-entitlements.plist"
                rights = plistlib.loads((SOURCE / "entitlements.plist").read_bytes())
                rights["com.apple.security.files.downloads.read-write"] = True
                entitlements.write_bytes(plistlib.dumps(rights))
            subprocess.run([
                "codesign", "--force", f"--sign={identity}", "--options", "runtime",
                *(["--timestamp"] if identity != "-" else []),
                "--entitlements", str(entitlements), str(extension),
            ], check=True)
            destination = plugins / extension.name
            if destination.is_symlink():
                raise RuntimeError(f"Cannot replace linked extension: {destination}")
            if destination.exists():
                shutil.rmtree(destination)
            shutil.copytree(extension, destination)
            subprocess.run(["codesign", "--verify", "--strict", str(destination)], check=True)

        verifier = contents / "MacOS" / "aem-verify-copy"
        subprocess.run([
            "xcrun", "swiftc", "-O", "-target", "arm64-apple-macos13.0", "-o", str(verifier),
            str(SOURCE / "AudioFacts.swift"), str(SOURCE / "VerifiedCopy.swift"), str(SOURCE / "VerifyCopyCLI.swift"),
        ], check=True)
        subprocess.run([
            "codesign", "--force", f"--sign={identity}", "--options", "runtime",
            *(["--timestamp"] if identity != "-" else []), str(verifier),
        ], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(verifier)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("--identity", required=True, help="Signing identity, or - for local QA")
    args = parser.parse_args()
    build(args.app, args.identity)
