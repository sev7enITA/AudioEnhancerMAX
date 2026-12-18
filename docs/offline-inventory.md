# Offline launch and signed environment inventory

The direct macOS development build offers an Offline launch profile. Quit any running instance of AudioEnhancerMAX and launch the app executable with `--offline`:

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX --offline
```

The launcher applies the macOS sandbox before starting the local server. The profile denies outbound IP connections from the application process and its children, with an exception for destinations classified as local to this Mac, including its loopback and own interface addresses. Companion pairing and optional integrations are unavailable during this launch. Model fetches use a local cache where supported. The profile leaves the saved privacy preferences available when you quit and return to a standard launch. Expressive voices, IPA, and automated speech helpers that use a separate deny-all sandbox require a standard launch. Those helpers apply their dedicated policy in that mode. macOS does not permit the second sandbox inside the Offline launch profile.

This profile covers the application process and its children. The operating system, browsers, and services outside that process are a separate trust boundary. Run the desired workflow under the profile and record its observed outcome before relying on an offline compatibility claim for a particular engine.

## Export and verify

In **Settings → Privacy & Offline**, choose **Download inventory**. The report records the running app version and build, the launch profile, effective permissions, detected engine and model states, PyAV and FFmpeg library versions, and hashes of the configured license notices.

The inventory distinguishes files observed during capture from expected revisions and hashes checked during inference. It is a signed snapshot of reported state. An egress test is a separate observation.

Verify a received inventory using the local app executable:

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
  --verify-offline-inventory ./AudioEnhancerMAX-offline-inventory.json
```

Add `--fingerprint` with the expected signer fingerprint received through a trusted channel. The verifier reports signature validity and key trust separately. A valid document with an unfamiliar key establishes integrity under the supplied key. It leaves the key's ownership undecided.

## Build provenance and process check

Packaged builds record the Git commit and clean or modified checkout state
observed by the packager. The inventory includes those values when present.
An unpacked source run reports the packaged provenance as unavailable. A commit
from a modified checkout identifies its source baseline. Only a separate
build verification can establish correspondence to an independently obtained
artifact.

Before a packaged Offline start, the app checks that macOS denies a connection
to its own temporary UNIX-domain socket. This check stays within the process
and sends no off-device request. An environment flag alone cannot start the
packaged Offline mode. The inventory records this local result separately
from observations of IP egress and other operating system processes.
