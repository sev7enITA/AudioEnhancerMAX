"""Embed and sign the macOS Finder and Quick Look extensions."""
import argparse
import plistlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


SOURCE = Path(__file__).resolve().parent
PACKAGE_TYPE = "com.fabriziodegni.audioenhancermax.verified-copy-package"
PACKAGE_EXTENSION = "aemverifiedcopy"
CASE_TYPE = "com.fabriziodegni.audioenhancermax.custody-case"
CASE_EXTENSION = "aemcustodycase"
DOCUMENT_PACKAGES = (
    (PACKAGE_TYPE, PACKAGE_EXTENSION, "AudioEnhancerMAX Verified Copy"),
    (CASE_TYPE, CASE_EXTENSION, "AudioEnhancerMAX Custody Case"),
)
SWIFT_EXTENSION_FLAGS = [
    "xcrun", "swiftc", "-O", "-application-extension", "-target", "arm64-apple-macos13.0",
    "-Xlinker", "-e", "-Xlinker", "_NSExtensionMain",
]
COMMON_SWIFT = [str(SOURCE / name) for name in ("AudioFacts.swift", "VerifiedCopy.swift", "VerifiedCopyPanel.swift")]
ACTIONS = {
    "inspect": ("InspectAudio", "Inspect audio"),
    "fingerprint": ("AudioFingerprint", "Audio SHA-256"),
    "verified-copy": ("VerifiedCopy", "Create Verified Copy"),
    "verify-copy": ("VerifyAudioCopy", "Verify Audio Copy"),
}
ACTIVATION = (
    'SUBQUERY(extensionItems, $item, SUBQUERY($item.attachments, $attachment, '
    'ANY $attachment.registeredTypeIdentifiers UTI-CONFORMS-TO "public.audio" OR '
    'ANY $attachment.registeredTypeIdentifiers == "public.file-url").@count == $item.attachments.@count).@count == 1'
)


COPY_ACTIVATION = (
    'extensionItems.@count == 1 AND SUBQUERY(extensionItems, $item, '
    '$item.attachments.@count == 1 AND SUBQUERY($item.attachments, $attachment, '
    'ANY $attachment.registeredTypeIdentifiers UTI-CONFORMS-TO "public.folder" OR '
    f'ANY $attachment.registeredTypeIdentifiers == "{PACKAGE_TYPE}").@count == 1).@count == 1'
)

CASE_ACTIVATION = (
    'extensionItems.@count > 0 AND SUBQUERY(extensionItems, $item, $item.attachments.@count > 0 AND '
    'SUBQUERY($item.attachments, $attachment, '
    'ANY $attachment.registeredTypeIdentifiers UTI-CONFORMS-TO "public.folder" OR '
    f'ANY $attachment.registeredTypeIdentifiers == "{PACKAGE_TYPE}" OR '
    f'ANY $attachment.registeredTypeIdentifiers == "{CASE_TYPE}").@count == $item.attachments.@count'
    ').@count == extensionItems.@count'
)

PRIVACY = {
    "NSPrivacyTracking": False,
    "NSPrivacyCollectedDataTypes": [],
    "NSPrivacyAccessedAPITypes": [{
        "NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategoryFileTimestamp",
        "NSPrivacyAccessedAPITypeReasons": ["3B52.1"],
    }],
}


def install_extension(extension, executable, details, plugins, identity, entitlements):
    extension_contents = extension / "Contents"
    (extension_contents / "MacOS").mkdir(parents=True)
    shutil.copy2(executable, extension_contents / "MacOS" / executable.name)
    (extension_contents / "Info.plist").write_bytes(plistlib.dumps(details))
    resources = extension_contents / "Resources"
    resources.mkdir()
    (resources / "PrivacyInfo.xcprivacy").write_bytes(plistlib.dumps(PRIVACY))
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


def extension_info(app_info, suffix, title, executable):
    return {
        "CFBundleIdentifier": f'{app_info["CFBundleIdentifier"]}.{suffix}',
        "CFBundlePackageType": "XPC!",
        "CFBundleDevelopmentRegion": "en",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": title,
        "CFBundleDisplayName": f"AudioEnhancerMAX · {title}",
        "CFBundleExecutable": executable.name,
        "CFBundleShortVersionString": app_info["CFBundleShortVersionString"],
        "CFBundleVersion": app_info["CFBundleVersion"],
        "LSMinimumSystemVersion": "13.0",
    }


def register_package(contents, info):
    exported = info.setdefault("UTExportedTypeDeclarations", [])
    document_types = info.setdefault("CFBundleDocumentTypes", [])
    for identifier, suffix, title in DOCUMENT_PACKAGES:
        if not any(item.get("UTTypeIdentifier") == identifier for item in exported):
            exported.append({
                "UTTypeIdentifier": identifier,
                "UTTypeDescription": title,
                "UTTypeConformsTo": ["com.apple.package", "public.content"],
                "UTTypeTagSpecification": {"public.filename-extension": [suffix]},
            })
        if not any(identifier in item.get("LSItemContentTypes", []) for item in document_types):
            document_types.append({
                "CFBundleTypeName": title,
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": [identifier],
                "LSTypeIsPackage": True,
            })
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))


def build(app: Path, identity: str) -> None:
    if identity != "-" and not re.fullmatch(r"[a-zA-Z0-9][^\x00-\x1f\x7f]*", identity):
        raise ValueError("Provide a certificate name, a certificate hash, or - for local QA.")
    contents = app / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    register_package(contents, info)
    plugins = contents / "PlugIns"
    plugins.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="audioenhancermax-finder-") as directory:
        staging = Path(directory)
        executable = staging / "FinderAction"
        read_only = SOURCE / "entitlements.plist"
        subprocess.run([
            *SWIFT_EXTENSION_FLAGS, "-o", str(executable), *COMMON_SWIFT,
            str(SOURCE / "FinderAction.swift"), str(SOURCE / "CustodySigningKey.swift"),
        ], check=True)
        for action, (name, title) in ACTIONS.items():
            details = extension_info(info, f"finder.{action}", title, executable)
            details["AEMAXFinderAction"] = action
            details["NSExtension"] = {
                "NSExtensionPointIdentifier": "com.apple.ui-services",
                "NSExtensionPrincipalClass": "FinderActionController",
                "NSExtensionAttributes": {
                    "NSExtensionServiceAllowsFinderPreviewItem": True,
                    "NSExtensionServiceFinderPreviewLabel": title,
                    "NSExtensionServiceRoleType": "NSExtensionServiceRoleTypeViewer",
                    "NSExtensionActivationRule": COPY_ACTIVATION if action == "verify-copy" else ACTIVATION,
                },
            }
            entitlements = read_only
            if action == "verified-copy":
                entitlements = staging / "verified-copy-entitlements.plist"
                rights = plistlib.loads(read_only.read_bytes())
                rights["com.apple.security.files.downloads.read-write"] = True
                entitlements.write_bytes(plistlib.dumps(rights))
            install_extension(staging / f"{name}.appex", executable, details, plugins, identity, entitlements)

        preview = staging / "VerifiedCopyPreview"
        subprocess.run([
            *SWIFT_EXTENSION_FLAGS, "-o", str(preview), *COMMON_SWIFT,
            str(SOURCE / "VerifiedCopyPreview.swift"),
        ], check=True)
        preview_info = extension_info(info, "quicklook.verified-copy", "Verified Copy Preview", preview)
        preview_info["NSExtension"] = {
            "NSExtensionPointIdentifier": "com.apple.quicklook.preview",
            "NSExtensionPrincipalClass": "VerifiedCopyPreviewController",
            "NSExtensionAttributes": {
                "QLSupportedContentTypes": [PACKAGE_TYPE],
                "QLIsDataBasedPreview": False,
            },
        }
        install_extension(staging / "VerifiedCopyPreview.appex", preview, preview_info, plugins, identity, read_only)

        case_action = staging / "CustodyCaseAction"
        case_sources = [str(SOURCE / name) for name in
                        ("AudioFacts.swift", "VerifiedCopy.swift", "CustodySigningKey.swift", "CustodyCase.swift")]
        subprocess.run([
            *SWIFT_EXTENSION_FLAGS, "-o", str(case_action), *case_sources, str(SOURCE / "CustodyCaseAction.swift"),
        ], check=True)
        case_info = extension_info(info, "finder.custody-case", "Audio Custody Case", case_action)
        case_info["NSExtension"] = {
            "NSExtensionPointIdentifier": "com.apple.ui-services",
            "NSExtensionPrincipalClass": "CustodyCaseActionController",
            "NSExtensionAttributes": {
                "NSExtensionServiceAllowsFinderPreviewItem": True,
                "NSExtensionServiceFinderPreviewLabel": "Audio Custody Case",
                "NSExtensionServiceRoleType": "NSExtensionServiceRoleTypeViewer",
                "NSExtensionActivationRule": CASE_ACTIVATION,
            },
        }
        case_entitlements = staging / "custody-case-entitlements.plist"
        case_rights = plistlib.loads(read_only.read_bytes())
        case_rights["com.apple.security.files.downloads.read-write"] = True
        case_entitlements.write_bytes(plistlib.dumps(case_rights))
        install_extension(staging / "CustodyCaseAction.appex", case_action, case_info, plugins, identity, case_entitlements)

        case_cli = contents / "MacOS" / "aem-custody-case"
        subprocess.run([
            "xcrun", "swiftc", "-O", "-target", "arm64-apple-macos13.0", "-o", str(case_cli),
            *case_sources, str(SOURCE / "CustodyCaseProjection.swift"), str(SOURCE / "CustodyCaseMCP.swift"),
            str(SOURCE / "CustodyCaseCLI.swift"),
        ], check=True)
        subprocess.run([
            "codesign", "--force", f"--sign={identity}", "--options", "runtime",
            *(["--timestamp"] if identity != "-" else []), str(case_cli),
        ], check=True)
        subprocess.run(["codesign", "--verify", "--strict", str(case_cli)], check=True)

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
