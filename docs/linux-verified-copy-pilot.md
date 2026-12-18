# Linux F01 verification pilot

Use the repository's read-only verifier to check a local F01 package received
from AudioEnhancerMAX Finder. It requires Python 3.11 or later and the
`cryptography` dependency used by AudioEnhancerMAX. On the Mac, the app bundles
the native `aem-verify-copy` verifier.

```sh
python3 scripts/verify_f01.py '/local/path/Verified Copy.aemverifiedcopy' \
  --expect-signer '<independently obtained signer SHA-256>'
```

The Python command returns a JSON result with separate audio integrity,
Ed25519 signature, custody chain and expected-key trust fields. Exit status
zero requires matching audio bytes and valid signed custody. If an expected
signing key is supplied, the key must match. Without an expected key,
`signerTrust` is `unconfirmed`, even when the audio and receipt verify.

Keep the selected directory on a local disk and verify offline. The command
reads only the receipt and its fixed-format audio filename from that directory.
It rejects changes to the opened files during the check and excludes filenames,
filesystem paths and audio from the output. The receipt covers the data fork
and locally recorded custody events. The output supplies no certification of
the source recording, examiner, original recording time or transfer.

## Optional Dolphin action

The experimental adapter needs Dolphin with KDE Frameworks 5.85 or newer,
KDialog, and the CLI requirements above. Install per user from a trusted copy
of this repository. Ensure `~/.local/bin` is on the Dolphin session's
`PATH`.

```sh
kde_data_dir=${XDG_DATA_HOME:-"$HOME/.local/share"}
install -d "$HOME/.local/bin" "$kde_data_dir/kio/servicemenus"
install -m 755 scripts/verify_f01.py scripts/verify_f01_dolphin.py "$HOME/.local/bin/"
install -m 755 packaging/linux/aem-verified-copy.desktop "$kde_data_dir/kio/servicemenus/"
```

Open Dolphin and choose **Verify AudioEnhancerMAX copy** for a single local
package directory. Linux reports package directories as regular directories, so
the action is listed on local folders and requires the `.aemverifiedcopy`
extension at launch. Supply a signer fingerprint from an independent source,
or leave it blank for an explicit unconfirmed result. The dialog displays audio
integrity, receipt signature, custody chain, and signer trust separately. It
creates no trust record and writes no receipt or audio. Remove the installed
service file and two scripts to uninstall the action.

The development pilot verified the actual Dolphin action and KDialog result
in an isolated Alpine Linux x86-64 graphical guest. Two physical Linux
desktop hosts and distribution packaging remain to be qualified.
