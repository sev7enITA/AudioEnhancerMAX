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

This pilot addresses the receipt format. Linux desktop packages, file-manager
actions and acceptance on two physical x86-64 hosts are separate F14 gates.
