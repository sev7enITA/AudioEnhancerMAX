# Project Studio 4.2 development preview

AudioEnhancerMAX is a local-first audio workstation. The macOS 4.2.6 candidate, build 4.2.6, introduces an end-to-end Studio workflow for subtitles, file identity, signed revisions and experimental pod synchronization. Stable distribution remains on hold. The public preview is source and documentation. The development branch exposes the source; the current installers remain on the downloads page.

## Edit, review and approve an export

```mermaid
flowchart LR
    A[Original media] --> B[Local transcription or SRT and WebVTT import]
    B --> C[Timeline edit with source-linked cue timing]
    C --> D[Review every visible cue]
    C --> E[Undo or redo as a new saved revision]
    E --> C
    D --> F[Preflight for selected subtitle format]
    F --> G[Exact subtitle file and report]
    G --> H[Signed approval referencing parent revisions]
```

Whisper Medium is bundled in the macOS QA edition. It produces word timestamps and detects language by speech segment. The timeline supports editing, splitting and joining cues, with source-linked timings following trims and moves. SRT preserves cue intervals. WebVTT can also preserve representable word timings. The advisory preflight flags overlaps, cues past media, reading speed, millisecond rounding and word-timing loss. The user can jump to a cue, revise it and rerun the check. Reports record the preflight, the Studio revision and the export SHA-256. Undo and redo persist when a project reopens.

## Share the media, history and approvals

```mermaid
flowchart TD
    M[Original media and SHA-256] --> P[File Identity ZIP]
    R[Signed activity register] --> P
    A[Signed subtitle approvals and parent IDs] --> P
    P --> V[Verify in Studio or in the browser]
    V --> Q{Selected signer matches?}
    Q -->|Yes| J[Import and preserve concurrent branches]
    Q -->|Different key| X[Block import and show fingerprints]
    V --> T[Distinguish unknown, retired and confirmed keys]
```

The ZIP includes the exact approved SRT or WebVTT, its report and the available approval lineage. An explicit link to a previous approval preserves the work ID when an audio replacement changes the source hash. Studio verifies the Ed25519 registry and revision signatures offline. The browser-based verifier checks the enclosed media and package evidence on the device. C2PA is an independent check of embedded media credentials when present. An installation-key signature ties the evidence to that key. The report records a local review decision. Attested reviewer identity and certified time remain separate requirements.

After signing a decision in **Compare revisions**, choose **Download evidence ZIP** to keep the exact original, revision and residual WAVs, comparison report and signed decision together. The ZIP carries the displayed reviewer identifier and the audio passage. A recipient can verify the exact bytes with the local app command:

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
    --verify-listening-evidence "Studio-listening-evidence.zip" \
    --expect-signer INDEPENDENTLY_OBTAINED_SHA256
```

The verifier reports the receipt signature, artifact matches and the expected key separately. When the fingerprint is omitted, key trust remains unconfirmed. The reviewer identity is self-declared.

## Synchronize the same work across pods

```mermaid
sequenceDiagram
    participant A as Pod A
    participant B as Pod B
    participant I as Optional index simulation
    B->>A: HTTPS with mutual TLS, work ID and cursor
    A-->>B: Signed batch of approvals and evidence
    B->>B: Validate active relay key, authors, signatures and source hash
    B->>B: Store verified approvals and cursor together
    B->>A: Request the next page from the saved cursor
    A-->>I: Optional signed IDs and decisions in the earlier simulation
    Note over A,I: Current transport operates without the index
```

Two independent local processes passed the TLS pilot. The receiver committed 48 approvals, rejected the retired relay key after rotation and resumed with the confirmed replacement. After exchange in both directions, the stores converged at 151 approvals and one official head. The receiver keeps exact source media locally. The pilot moves incremental approvals and evidence. Individual portable ZIPs retain their 128-approval cap. Incremental transfers can synchronize histories beyond that cap. Remote-host deployment remains a separate qualification step.

## Evidence and expected benefits

| Area | Expected benefit | Validation scope |
| --- | --- | --- |
| Editing and review | Less rework from disconnected subtitle files and clip edits | Synthetic Italian, English and bilingual QA, including SRT and WebVTT round trips |
| Governance | Inspect which installation key approved which export and retain competing decisions | Signed-package verification, tampering checks, trust changes and fork resolution |
| Collaboration | Resume sharing after interruption without resending the full history | Two-process TLS pilot on one host. No remote-host performance or availability claims |
| Quality | Give reviewers actionable checks and traceable evidence | 258 automated tests passed for the development candidate. Representative speech quality and reviewer identity assurance remain open |

- [Development source](https://github.com/sev7enITA/AudioEnhancerMAX/tree/codex/audioenhancermax-426-dev)
- [Detailed website walkthrough](https://www.fabriziodegni.com/AudioEnhancerMAX/development-4-2.html) · [Italiano](https://www.fabriziodegni.com/AudioEnhancerMAX/development-4-2-it.html)
- [Current downloads](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html)
