# Feature Guide

See the [capability catalog](capabilities-and-versions.md) for player controls, platform availability and version evidence.

## Audio Cleanup

- AI noise removal through DeepFilterNet when available, with noisereduce fallback.
- Specific noise tools for wind, buzzing, static, reverb, echo, breaths, mouth sounds, and long silences.
- Conservative wet/dry mixing is used in key filters to preserve natural voice texture.

## Enhancement

- Studio sound chain for warmth, presence, de-essing, compression, and limiting.
- Auto EQ profiles for voice-forward output.
- LUFS normalization for podcast and broadcast targets.
- Frequency restoration and optional Demucs music preservation.

## Reviewable Delivery

- Five fixed delivery profiles for podcast, online video, audiobook, lossless archive, and source-quality master workflows.
- Delivery Compliance Lab with integrated loudness, 4× oversampled true-peak estimate, clipping, sample-rate, channel, and duration evidence.
- Transparent rule-level guidance for podcast, video, audiobook, EBU R128 broadcast, source-master, and archive targets; results are not certification.
- Randomized blind A/B listening that reveals original/processed mapping only after the user’s choice.
- Processing Report schema 2 with app build, SHA-256 source/output provenance, pipeline, privacy, and compliance evidence.
- Project Capsule ZIP with a verification manifest, processed output, and available report, compliance, transcript, EDL, and listening-review artifacts. Original audio is excluded by default.

## AI Workflow

- Smart Enhance derives its processing profile from local signal measurements and explains the observed issues.
- Precision Speech Editor uses transcript timing and acoustic evidence to propose reviewable edits.
- Ollama/Gemma is available for supported editorial assistance workflows when enabled.

## Transcription

- Faster-Whisper transcription with word-level timestamps.
- Streaming transcription endpoint for real-time UI updates.
- Export formats: TXT, SRT, VTT, and JSON.
- Partial transcripts are saved incrementally for crash resilience.

### Project Studio subtitles

Select an audio clip and open **Subtitles** to generate editable, timed captions with the bundled macOS Whisper model. Studio detects the language for each speech region and retains the original recording times. Click a subtitle in the timeline to review its text, adjust its timing and mark the cue reviewed. Source-linked subtitles follow clip edits. Imports can use project time or the selected audio source's time.

Studio reads and writes SRT and WebVTT. SRT carries cue-level intervals. WebVTT can also carry inline timing markers. Studio shows cue-only imports as such.

Choose the export format and run **Check before export**. The local check lists cue overlaps, cues past the end of audible media, reading speeds above 20 non-whitespace characters per second, timings that require a minimum duration of one millisecond, WebVTT word-timing loss and cues awaiting review. Open a finding to jump to its cue. Findings are advisory and the check runs again on demand after edits, review decisions or format changes. The revision report records the check, source references, word times, review state and SHA-256 of the subtitle file.

Use **Undo** and **Redo** in Subtitles or History to restore saved editing states, including after reopening the project. Each operation creates a revision and preserves the activity log. A new edit clears the redo branch. Navigation follows the retained project revisions.

### Project Studio file identity

Open **File identity** from the Assets panel to check the original's SHA-256, inspect embedded C2PA credentials offline and view actions associated with these exact bytes across Studio projects. The register captures source imports, clip and subtitle edits, review changes, undo/redo and subtitle or audio delivery actions. Older projects can contribute the adjacent revisions that Studio still retains.

**Share file and history** creates a single ZIP with the original media and its register. Studio signs the complete register, including the media SHA-256, with a local Ed25519 key. It also signs local activity entries and retains the original signatures on entries received from other installations. The app seals previously recorded local entries when first shown or shared. Legacy shared entries can appear in the signed register with their original unsigned status.

**Import file identity ZIP** verifies the register signature, individual signatures and media SHA-256 offline before merging. An expected signing-key fingerprint can be supplied from a separate channel to confirm the sender’s key. The signature proves integrity under a key. The app shows the fingerprint so recipients can compare it against the one they expect. Older unsigned ZIPs can be re-exported as signed packages from the installation that holds their register. C2PA verification still applies independently to the original media. Colleagues exchange updated packages to share later changes.

Use **Assets → Trusted signers** to confirm a name and key fingerprint after checking it with the signer. The local list applies across projects and stays on this installation. When you select an expected signer, Studio stops the import if the verified ZIP uses a different key. With **Any signer**, a cryptographically valid ZIP can still be imported. Studio flags an unknown key, signals when the same file previously arrived from a trusted signer, and identifies retired keys after a confirmed replacement. Use **Replace key** to confirm a rotation and **Remove trust** to remove a signer from this installation.

### Approved Studio revisions

Open **File identity → Approved revisions** for the single audible source of a timeline. Review all visible subtitle cues, choose SRT or WebVTT and sign the saved Studio revision. The approval includes the exact subtitle export and report, their SHA-256 fingerprints, the source fingerprint and the IDs of the selected parent approvals. To continue a work after replacing the source file, enter its previous approval ID explicitly. The work ID stays stable and the new revision carries the new media fingerprint.

An exchanged File Identity ZIP carries the approvals and their evidence. Reimport preserves concurrent branches. The original approving key can designate a revision official by including every current branch head of the same work. This policy applies to the branches available locally and uses installation keys. Verify identity and authority with the parties before sharing in a governance workflow. **Verify a package** checks the ZIP and approvals entirely in the browser. The browser verifies the enclosed media against the register. Earlier media referenced by the history retain distinct fingerprints and can be verified against their own packages.

## Text-to-Speech

- Kokoro local voices for expressive English narration when installed locally.
- Edge Neural voices for multilingual synthesis as an optional external TTS engine; selected text is sent to Microsoft Edge TTS when used.
- Personal Voice Studio creates named reusable profiles with per-voice language, style, speed, pitch and warmth defaults. Enrollment and synthesis remain local and require explicit confirmation that the user owns or may clone the voice.
- The versioned adapter probes the configured MakeMyVoice sibling runtime at execution time instead of hard-coding its current backend. Existing MakeMyVoice voice banks are linked without copying their recordings.
- Adding another recording improves the reusable zero-shot reference. For profiles linked from a MakeMyVoice bank, the interface reads and reports MakeMyVoice's current fine-tuning dataset target (currently 15 minutes); training, A/B validation and activation remain explicit MakeMyVoice workflow gates. An activated profile model is used automatically when compatible with the active backend. AudioEnhancer-owned profiles remain zero-shot/reference profiles until handed off to MakeMyVoice.
- Expressive rewrite mode can prepare text for more natural spoken delivery.

## Monitoring and ETA

- System monitor distinguishes whole-system CPU, Apple SoC cluster residency, and the AudioEnhancerMAX backend plus active model workers; GPU, ANE, RAM, power, and thermal state remain system-wide where supported.
- Adaptive ETA uses history or live progress when the engine exposes meaningful milestones. Monolithic local-model calls and remote TTS show elapsed time instead of a fabricated remaining-time estimate.

## Edge Workers

- Android worker app receives safe DSP tasks from the master node.
- UDP discovery and manual registration are supported on trusted local networks.

## 3.8 delivery integrity

Verified float checkpoints, immutable result revisions, conversion invalidation, exact-format delivery evidence and revision-bound capsules are implemented. See [validation and limits](revision-delivery.md). REA is a developer research tool, not a bundled commercial DSP engine.
