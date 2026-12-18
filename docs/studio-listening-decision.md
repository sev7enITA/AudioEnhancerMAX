# Signed Studio listening decisions

Open **Compare revisions**, select an earlier revision, and render a passage.
The three WAVs represent the original, revision, and residual on the same
timeline. After listening, enter a reviewer identifier and sign the decision.
The available outcomes are acceptance of the passage, further work, and
inconclusive. Each comparison retains one decision. Render a fresh comparison
to capture another reviewer or a changed decision.

Studio checks the exact comparison report and all three WAVs before it signs.
The decision contains the report digest, the two revision and document digests,
the passage in sample frames, channel, and three WAV digests. Download the
decision alongside the evidence report and WAVs to support an independent
check. Signing leaves the project and rendered audio unchanged.

The Ed25519 signature covers the canonical UTF-8 JSON array
`["audioenhancermax.studio-listening-decision/v1", claim]`. The canonical JSON
sorts keys, uses no whitespace between tokens, and writes Unicode directly.
The signing key fingerprint is SHA-256 of the raw public key. A receiving
reviewer compares it with a fingerprint obtained through a separate trusted
channel and recomputes the four file digests. The reviewer identifier is
self-declared and the timestamp uses the signature device's local clock.
