# Changelog

All notable changes to AudioEnhancerMAX are documented here. [Latest public release](https://github.com/sev7enITA/AudioEnhancerMAX/releases/latest) · [Download channels](README.md#downloads)

## 4.3.1 / build 4.3.3 (Voice Production development preview)

- Deliver up to eight alternate-language audio tracks in a single MP4. Match each saved WAV to the source recording and its timeline placement, preserve encoded source streams, and record a receipt for each language.
- Preview editable manuscripts from EPUB reading sections and PDF pages with selectable text before rendering narration. Identify empty sections and keep the original document outside narration storage.
- Extract time-aligned voice and background assets using the optional pinned UVR pack. Use the existing Studio mix and audition tools to review the estimated stems.
- Convert isolated speech with the optional registered local RVC Project CLI. Blend two converted outputs at a chosen ratio and save the result as a new Studio asset.
- Receive an explicitly marked Studio transfer from a supported paired iOS Companion. The Mac operator opens the verified recording from Connections.
- Resume specifically authorized batch or narration jobs through local MCP. The default profile exposes read-only tools.

## 4.3.0 / build 4.3.2 (Voice Production development preview)

### Studio dubbing and delivery

- Build a dub from Dialogue clips or reviewed subtitle cues. Cast voices by speaker and language, edit a localized line, and import paired SRT cues with matching timing.
- Bring high-coverage single-speaker labels from signed Speaker Analysis into source subtitles for editorial review. Keep ambiguous and overlapping speaker regions available for manual review.
- Keep existing Dialogue slots fixed. Allow optional pitch-preserving speed-up up to 15% for overlong Dialogue lines, with measured timings and an error when the full take will still not fit.
- Reuse verified, unmodified takes across retries. Preview both versions, check generated speech against the script using local Whisper, and keep a report tied to the auditioned project revision.
- Start subtitle dubbing as a separate editable speech track, muted on insertion so the original mix stays playable. Export an alternate-audio MP4 from a verified Studio WAV and compatible imported MP4 or MOV.

### Batch, voice production and models

- Save batch status on disk and resume interrupted batches or retry failed recordings from the Batch panel. Use a native-selected folder to monitor stable local files and add individual recordings to a batch.
- Use recognition vocabulary in streaming transcription and preserve the original recognition text and timing when a correction changes the displayed text.
- Design Italian and English voices with editable instructions and a seed. Save an auditioned Qwen3 reference for reuse with the installed local Base model. Withdraw consent for a personal voice profile to block new renders in AudioEnhancerMAX.
- Render a TXT or Markdown manuscript by chapter with per-character casting, reusable takes, progress and restart recovery. Export chapter WAVs, cue sheet and a receipt. A local FFmpeg installation enables chaptered M4B assembly.
- Dictate locally with push-to-talk, recover the last recording, and copy the reviewed transcript. An optional macOS shortcut requires Accessibility permission from the operator.
- Query model inventory, batch history, narration status and a redacted Studio dub plan through a local read-only MCP stdio command.
- Transfer authorized local voice profiles as verified bundles. Import requires a new consent confirmation.
- Resume supported pinned model downloads when a network transfer is interrupted. Keep the existing installation until replacements pass verification.
- Inspect installed model packs, requirements, provenance and pinned speaker files in Settings. Qwen3, speaker analysis and separation retain their model-specific install requirements.

## 4.2.74 / build 4.2.77 (Development)

- Fix JSON export and audit signing for overlap analysis windows that use local separator padding.

- Add a local Studio Analysis pilot for diarization, source-aligned Solo and estimated two-speaker overlap separation.
- Record indeterminate F18 screening by source interval. English single-speaker windows can include raw model output with the optional verified model.
- Suggest cross-file voice profile matches only when requested. Require operator confirmation and preserve signed analysis and decision receipts.
- Review automatic label merges in the signed audit. Detected simultaneous speech blocks a merge.
- Transcribe a Solo track locally with an installed faster-whisper model and export signed, source-aligned word timestamps for human review.

## 4.2.73 / build 4.2.75 (2026-12-20)

Direct macOS release candidate for Apple Silicon. See the [complete release notes](releases/RELEASE_NOTES_v4.2.73.md) and [current installer availability](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html).

### macOS workspace and routing

- Add a contextual native toolbar for Record, Edit, Mix and Export. Use AppKit Liquid Glass where supported. Reveal Split Clip when the selection and playhead permit a cut.
- Add a visible New Project action and Command+N. Reset View restores panel and zoom state while preserving the edit and playhead. Reset Timeline clears clips, markers and subtitles as one undoable revision and preserves source media and tracks.
- Choose an explicit recording device and one or more outputs for Timeline Play and Stream Mix Preview. Route the mix while recording to a dedicated track. Block capture during an unresolved project switch, close capture on leaving Studio, and stop playback if an explicit output becomes unavailable.
- Provide Resume Studio, a first-run Workflow Launcher, the forensic Evidence Desk, and a switch to hide Home previews.

### Editing and measurements

- Add numeric clip and playhead controls, precision cut/copy/paste, marker notes and progressive Undo and Redo. Keep navigation gestures and zoom outside the edit history.
- Add the Index and Analysis workspaces. Measure integrated loudness, true peak and clipping locally for a selected interval and bind its result to a project revision.
- Import or export timeline editing values in CSV and JSON. Preview edits, confirm regional number and date formats, review conflicts from older revisions and inspect before/after values in the edit audit.
- Bundle task-based Academy guides in the app.

### Local Dialogue and governance

- Bring individual Dialogue takes into Studio. Add local pronunciation dictionaries, context-aware take reuse, supported scene continuity, generated effects, timed multilingual dubbing and streaming previews.
- Provide local speech interruption and contextual voice-conversation workflows in compatible configurations. Keep model-, voice- and hardware-dependent qualification in Experimental Labs.
- Add Finder verified copy, offline verification and multi-source custody cases. Show integrity, signature and key trust as separate results.
- Extend optional, revision-linked comparison, reviewer and delivery workflows with source provenance, voice terms and human decisions. Surface their evidence and pilot status in Labs, Roadmap and the Feature Graph.

## Mac App Store 4.1.18 and Companion 1.0 (2026-12-04)

- Mac 4.1.18 (build 4.1.22) adds local C2PA file verification, multitrack Studio, and Review Desk for captions, chapters, clips and A/B listening. It also brings timed narration, short-clip peak normalization, and the Music brief builder to the Mac App Store.
- Companion 1.0 is the first App Store release for iPhone and iPad. It includes local selection editing, C2PA and SHA-256 verification, and caption, chapter and clip review with JSON handoff.
- The [App Store release notes](releases/APP_STORE_2026-12-04.md) link to both Apple listings and the separate Mac and Android direct packages.

## 4.2.7 stable / build 4.2.8 (2026-12-13)

Stable macOS distribution of the 4.2.7 Project Studio workflow. The new build number distinguishes the stable package from the 4.2.7 preview already uploaded to Apple.

- Review and edit subtitle cues and word timings alongside the Project Studio timeline.
- Keep previous preflight findings visible after edits, with their revision and format. Rerun preflight before downloading subtitles from a changed revision. Export reports record the outcome.
- Export audio, subtitles, reports and portable projects from one panel. Open clip and cue actions with a secondary click or from the keyboard, and control contextual tips in the Panels menu.
- The direct macOS build adds Finder actions to inspect local audio or calculate its SHA-256 without opening the main app. Both actions read the selected file without modifying it.
- Identify the stable channel in the app. Offline QA used Italian and English speech and verified timing after a cut and the checksums of the WAV, SRT and WebVTT exports.

## 4.2.6 development preview (2026-12-13)

Development source preview for macOS. The QA artifact used version and build 4.2.6. Public stable distribution remains on hold. [Workflow and evidence](docs/studio-4-2-development.md).

- **4.2.0** introduced local word-timed subtitles in the Studio timeline, Italian and English transcription QA, editable cue text and timing, source-linked timing after cut and move, SRT and WebVTT import and export, review status and revision-bound JSON evidence.
- **4.2.1** added an advisory preflight for overlap, reading speed, media bounds, millisecond rounding, WebVTT word-timing loss and cues awaiting review. Findings link back to the timeline and are recorded in the export report.
- **4.2.2** added persistent Undo and Redo and a SHA-256-linked File Identity ZIP containing the source and activity register. Studio merges shared activity and displays the media's C2PA status when available.
- **4.2.3** added Ed25519 signatures for the register and activity, offline reimport verification and optional expected-key matching.
- **4.2.4** added a local trusted-signer roster with confirmation, replacement and removal of keys, and an import block for a key different from the selected signer.
- **4.2.5** added signed approvals of exact media, subtitle exports and reports, parent links, concurrent branches, previous revision linkage across media changes and browser-side verification of packages.
- **4.2.6** adds an optional pod pilot with mutual TLS 1.3, a work-scoped certificate allowlist, active relay-key verification, permitted approval authors and signed incremental batches. The local two-process test resumed after interruption and converged at 151 approvals after rotating a relay key. Portable ZIPs retain the 128-approval cap. Deployment across separate hosts remains to be qualified.

Development QA recorded 258 passing automated tests. The examples demonstrate workflow behavior. Representative speech accuracy and remote-host performance remain open.


## [3.9.0 / build 3.9.2] - 2026-10-27

### Added

- Promote the Music brief assistant from Experimental 1 to stable: six original presets, deterministic local prompt construction, editable arrangement, separate lyrics, copy and JSON export.
- Optional local Ollama suggestions remain separate until reviewed and explicitly appended. Cloud-named and remote models are excluded; permission, timeout and stale-result checks preserve the current draft.

### Distribution

- Restore the stable application identity and existing stable data path. Experimental 1 remains a separate installation and does not migrate its data automatically.
- Refresh pinned aiohttp, certifi, filelock, Pillow, yarl and setuptools versions for the release runtime and build.
- Update installation guidance to distinguish bundled codecs and core features from optional engines. Music brief drafts are session-only; export before closing. This release does not generate music or call MiniMax.

See [release notes](releases/RELEASE_NOTES_v3.9.0.md) and [package verification](releases/DIRECT_BUILD_3.9.2.md).

## [3.8.3 / build 3.8.4] - 2026-10-18

### Fixed

- Keep optional services disabled when privacy preferences are missing, unreadable or invalid. Preserve valid saved choices, reject non-boolean permissions and show an actionable recovery message.
- Preserve the full speech edit list used by each new render. Project capsules export that render's decisions and transcript, even after later edits or retranscription. Older renders without a snapshot explicitly report missing evidence.
- Calculate capsule hashes and sizes from the exact bytes written to the archive. Report unknown execution location when a usable report bound to the selected audio is unavailable.
- Stream uploads in bounded chunks and run file import and decoding in a worker, keeping API requests responsive. Remove partial input and converted audio when import fails.

The direct macOS package is Developer ID signed, Apple notarized and stapled. Version 3.8.3/build 3.8.4 passed packaged runtime verification and 101 Python tests, 8 subtests and 5 JavaScript tests. The separate 3.8.2/build 3.8.3 App Store submission continues unchanged. See [release notes](releases/RELEASE_NOTES_v3.8.3.md) and [package evidence](releases/DIRECT_BUILD_3.8.4.md).

### Documentation

- Publish English and Italian articles connecting documented AI risks to scoped product controls, with original application screenshots, source references and explicit limitations.

## [3.8.2 / build 3.8.3] - 2026-10-18

### Fixed

- Correct speech-detection parameters for the pinned Faster-Whisper runtime in standard and streaming transcription. Previously, local transcription failed before inference with an unsupported `threshold` argument.
- Add four regressions covering both transcription paths and their no-speech fallback against the installed VAD options contract.
- Declare the HTTP library imported by Faster-Whisper explicitly so clean installations can load the transcription runtime.
- Publish the corrected direct-download DMG as version 3.8.2/build 3.8.3 under an explicit build-number filename. Preserve the old DMG as a historical preview.

### Distribution and presentation

- Present stable notarized 3.7.0 and internally validated 3.8.2/build 3.8.3 side by side, with a changelog and download for each, leaving the choice to the user.
- Bring AI governance into the website value proposition: human control over speech edits, reversible decisions, preserved originals and documented transformations.
- The direct 3.8.2/build 3.8.3 package is signed but not notarized. The separate App Store candidate was submitted on 16 October; last portal verification on 17 October showed Waiting for Review. Internal validation does not imply Apple approval.
- 79 Python tests and 4 JavaScript tests passed during the direct-build release. Packaged processing, normal/streaming transcription, speech edits, exports and capsule checks passed with an existing local model cache. This presentation update does not change those binaries.

See [3.8.2 release notes](releases/RELEASE_NOTES_v3.8.2.md) and [exact direct-build evidence](releases/DIRECT_BUILD_3.8.3.md).

## [3.8.2] - 2026-10-15

### Release presentation

- Refine release descriptions and feature lists around the delivered audio workflow.
- Align website, desktop landing page, documentation and distribution metadata.
- Refresh source, website and signed macOS preview packages. Audio processing behavior is unchanged.

## [3.8.1] - 2026-10-15

### Presentation corrections

- Remove long-dash punctuation from website, desktop interface, documentation and release copy, including HTML entities and JavaScript escapes.
- Extend the existing CI punctuation check to decoded HTML and escaped forms across owned text assets.
- Update the SourceForge description and feature list for the 3.8 revision/export workflow and the signed-preview distribution status.
- Refresh source, website and signed macOS preview packages. Audio processing behavior is unchanged from 3.8.0; Apple notarization still requires the developer-team agreement.

## [3.8.0] - 2026-10-15

### Added

- Revision-bound processing and speech-edit outputs, exact-export compliance evidence, and revision-bound A/B reviews and Project Capsules.
- Source/options/build/runtime-aware checkpoints with lossless float snapshots and explicit non-resumable paths.
- Thirteen API/audio regressions and four frontend state regressions.

### Fixed

- Reprocessing an existing file can no longer serve an old cached WAV/MP3/FLAC conversion.
- A missing processed result no longer falls through to the original audio.
- Changed source bytes, effective settings, application build or corrupt checkpoint data force a clean run.
- Dynamic tuning now always measures the original, including during resumption.
- Delivery guidance, speech-edit review and capsule export follow the selected revision and encoded format.
- New runs clear old results, and late frontend responses are discarded.
- Preserved and published the previously local JIT-free macOS, personal-voice and telemetry changes.

### Dependencies and validation

- Updated FastAPI 0.143.2, Starlette 1.8.0, python-multipart 0.0.32 and multidict 6.9.1; source runtime requires Python 3.11+.
- 75 Python tests and 4 JavaScript state tests passed. Installed build environment: pip check passed, pip-audit reported no known vulnerabilities on 2026-10-15.
- Apple notarization is pending a developer-team agreement (HTTP 403). The new direct macOS build remains a preview until accepted and stapled; source publication is independent of this gate.

See [release notes](releases/RELEASE_NOTES_v3.8.0.md).

## Historical development and App Store candidates

### Development line - 2026-08-22

#### Added

- Added named reusable personal-voice profiles with saved language, style, speed, pitch and warmth defaults, explicit voice-owner consent, repeated enrollment, and automatic discovery of existing MakeMyVoice voice banks.
- Added a versioned subprocess adapter that probes MakeMyVoice's current backend/model/version at runtime, keeps the two Python environments isolated, and uses an approved profile-specific fine-tuned model when MakeMyVoice exposes one.
- Added API-level profile enrollment, listing and settings updates, plus runtime engine/version/execution metadata on personal-voice synthesis.
- Added AudioEnhancer backend-and-worker CPU/RAM metrics alongside whole-system and Apple SoC CPU readings.

#### Fixed

- Voice samples are no longer accepted by an upload control and then silently ignored in favor of the selected stock voice; synthesis now requires and uses a saved personal profile.
- TTS operations without fractional engine progress now show elapsed time and an explicit execution-boundary explanation instead of extrapolating a false one-second ETA from a synthetic 5% milestone.
- Apple `macmon` CPU cluster residency no longer overwrites the whole-system CPU value collected by `psutil`.

#### Validation

- Exercised the linked `FabFab` profile end-to-end with the current MakeMyVoice `f5_mlx` runtime and confirmed a 24 kHz cloned output conditioned by the stored voice bank.
- Added profile persistence, consent, dynamic-adapter and TTS-routing regression tests.

### App Store candidate build 3.7.4 - 2026-08-20

#### Fixed

- Added the provisioning profile's explicit application identifier and Apple developer team identifier to the main application signature.
- Added a build-time assertion that rejects any future Mac App Store package whose signed main bundle is missing either identifier.

#### Validation

- Build 3.7.3 reached App Store Connect but exposed warning 90886 because the identifiers were present in its profile but absent from its code-signature entitlements.
- Build 3.7.4 supersedes 3.7.3 for TestFlight and App Review.
- Transporter delivered build 3.7.4 to App Store Connect on 20 August 2026 at 22:13 CEST with no delivery issue or warning.

### App Store candidate build 3.7.3 - 2026-08-20

#### Fixed

- Embedded the explicit Mac App Store Connect provisioning profile required for TestFlight eligibility.
- Removed PyInstaller's mirrored `Contents/Frameworks/PrivacyInfo.xcprivacy` symlink so the package exposes only the canonical regular privacy manifest under `Contents/Resources`.
- Made reused App Store bundles adopt the requested marketing and internal build versions before their complete nested re-signing.

#### Validation

- The 3.7.3 PKG passed installer-signature, deep code-signature, bundle/version, embedded-profile, privacy-manifest and payload checks before Transporter delivery.
- App Store Connect profile scope was verified for `BR9VY292BU.com.fabriziodegni.audioenhancermax`, macOS, and the selected Mac App Distribution certificate.

### App Store candidate build 3.7.2: 2026-08-15

#### Added

- Delivery Compliance Lab with local integrated-loudness, 4× oversampled true-peak estimate, clipping and sample-rate checks across podcast, video, audiobook, EBU R128 broadcast, source-master and archive targets.
- Rule-level pass/warn/fail evidence with an explicit workflow-guidance disclaimer; no certification claim is made.
- SHA-256 provenance for original and processed artifacts in the processing report.
- Portable Project Capsule ZIP containing the processed output and available report, compliance, transcript, EDL and blind A/B review evidence; original audio is opt-in and excluded by default.
- Blind A/B decision endpoint that records the revealed listening preference as subjective review evidence.
- Review Deck UI for compliance inspection, blind listening and privacy-aware evidence export.

#### Changed

- Processing report schema advanced to version 2 with application build, delivery-compliance and provenance fields.
- App Store candidate build advanced from 3.7.1 to 3.7.2 while retaining marketing version 3.7.0.
- Public features and roadmap now distinguish the eight delivered foundations from remaining research candidates.

#### Validation

- Added six automated tests for delivery thresholds, silence, clipping, manifest hashing, source opt-in and archive path safety.
- Final signed-package, TestFlight and Apple review validation remain separate gates until the 3.7.2 artifact is built and uploaded.

## [3.7.0] - 2026-08-14

Version 3.7 promotes the trustworthy-editing work originally planned for 3.6 into a major product step: the Mac app is now native-windowed, core processing is deterministic and auditable, speech edits are non-destructive and reviewable, delivery is profile-driven, and optional data flows are independently controlled.

### Added

- First-launch system readiness flow for macOS with required and optional capability checks.
- Local runtime configuration endpoint with versioned acknowledgement in private app storage.
- Vendored WaveSurfer 7.12.10 runtime and BSD-3-Clause license for offline waveform rendering.
- Smart Enhance 2.0 local diagnosis for level, noise, clipping, silence, hum and bandwidth.
- Conservative, Balanced and Maximum explainable processing profiles.
- Runtime capability registry that discloses packaged neural engines and active DSP/heuristic fallbacks.
- Per-job local JSON quality report with before/after indicators, pipeline engines and privacy evidence.
- Unit and API-path coverage for diagnosis, profiles, registry and report generation.
- Precision Speech Editor with revisioned non-destructive EDL, word-level and acoustic candidates, per-edit preview and reviewed rendering.
- Transcript-linked manual cut/mute proposals, persisted bounded undo/redo, and EDL JSON/CSV export.
- Fixed Podcast, YouTube, Audiobook, Lossless Archive, and Source Master delivery profiles with auditable overrides.
- Persisted privacy controls enforced for external TTS, local Ollama editorial assistance, and trusted-LAN processing.
- Readable and printable governance reports while retaining canonical JSON downloads.
- Native AppKit/WKWebView shell with an AudioEnhancerMAX-owned application menu and About window.
- Native Open and Save panels for sandbox-compliant file selection and export.
- Bundled Faster-Whisper Medium model and Silero VAD asset in the Mac App Store distribution.
- Embedded PyAV/FFmpeg media path for App Store builds, removing the prior dependency on an external FFmpeg executable.

### Changed

- Desktop UI no longer loads WaveSurfer or SourceForge scripts from external domains.
- Desktop packaging records its distribution channel so App Store checks can enforce stricter self-contained requirements.
- macOS setup documentation now distinguishes direct-download and future App Store packages.
- DSP parameters are selected from deterministic audio measurements; Ollama/Gemma no longer controls the processing chain.
- Smart Mode interface renamed to Smart Enhance and now shows the selected profile, measured issues and actual local engine.
- Destructive speech-cleanup toggles are replaced in the primary UI by candidate-by-candidate review; legacy processing fields remain API-compatible.
- Public feature and roadmap pages distinguish delivered v3.7 capabilities from future research candidates and document local/LAN/external boundaries.
- App name, version, build metadata, About content, website and release documentation now identify the product as AudioEnhancerMAX 3.7.0.
- The public website now separates delivered 3.7 foundations from future research candidates and links claims to release evidence.

### Security and governance

- Readiness diagnostics remain local and do not invoke package managers, request administrator privileges, or silently install third-party software.
- Missing mandatory Store components block startup; unavailable optional engines remain visible with their fallback impact.
- Smart Enhance profiles no longer enable destructive speech edits; filler, repetition, pause, breath and mouth-click changes route through Precision Editor.
- The embedded HTTP service binds only to `127.0.0.1`, terminates with the native app, and no longer opens the user's default browser.
- Trusted-LAN cluster discovery and processing are opt-in and disabled at launch.
- Runtime permissions independently gate external TTS, local Ollama editorial assistance, and trusted-LAN processing.
- App Store capabilities are derived from packaged modules and assets; unavailable engines are disclosed or hidden instead of being advertised optimistically.

## [3.5.2] - 2026-07-16

### Added

- Apple Silicon macOS desktop launcher and repeatable `.app`/`.dmg` packaging workflow.
- Community Roadmap pages with feature proposals and interest signaling.
- Bespoke SVG interface icon set and local SourceForge award fallback.
- macOS packaging documentation covering data locations, external services, model downloads, signing, and notarization status.

### Changed

- Mutable desktop data now uses `~/Library/Application Support/AudioEnhancerMAX` in frozen builds.
- Public presentation and roadmap links now target the `sev7enITA` repository.

### Security and governance

- The desktop server binds to loopback by default.
- The release documentation distinguishes bundled processing components from network-dependent TTS, external Ollama integration, downloadable model weights, and FFmpeg-dependent formats.

## [3.5.1]: 2026-07-07

### Release Hardening
- Fixed clean-clone packaging by allowing `app/models/` to be tracked again.
- Added API input validation for file IDs, download formats, audio versions, batch IDs, and preset names.
- Replaced unsafe `tempfile.mktemp()` usage with atomically created temporary files.
- Restricted default CORS origins to local development URLs; LAN exposure now requires explicit `AEMAX_CORS_ORIGINS`.
- Added `edge-tts` and `kokoro` to runtime dependencies to match the current TTS implementation.
- Smart Mode now reports the detected Ollama/Gemma model instead of hard-coding a model name in responses.

### Public Relaunch
- Updated README, website, landing page, and contribution links for `sev7enITA/AudioEnhancerMAX`.
- Added SourceForge Rising Star recognition to the public presentation.
- Reframed public claims around local-first processing, explicit optional external services, and AI governance transparency.
- Added real documentation pages for getting started, features, API, edge computing, onboarding, FAQ, and translation notes.
- Synced the app-served landing page with the deployable `web/` site.

### Android Worker
- Aligned Android worker metadata with the existing v1.2.0 APK release.
- Documented JDK 17/21 requirement and the known JDK 25 build incompatibility.

## [3.5.0]: 2026-04-27 🚀 MAJOR RELEASE

### ⚡ Non-Blocking Server Architecture
- Complete `asyncio.to_thread()` refactor: server stays responsive during 20+ minute Whisper/Demucs jobs
- `/api/health` responds instantly even under full CPU load (transcription, diarization, DSP pipeline)
- Each DSP filter step runs in its own thread for maximum event-loop freedom
- `AbortController` with 3s timeout on all frontend polling: no more stalled requests

### 📡 Real-Time Streaming Transcription (SSE)
- **NEW**: `POST /api/transcribe/stream`: Server-Sent Events endpoint for segment-by-segment delivery
- Text appears in the UI within seconds of starting: no more blank screen for 20 minutes
- Auto-download in SRT, VTT, JSON, or TXT with proper subtitle timestamps
- Custom output filename: user chooses the file name before starting
- Client-side SRT/VTT formatters with precise `HH:MM:SS,mmm` timestamps

### 💾 Crash-Resilient Incremental Delivery
- Transcripts saved to disk after EVERY segment (`{file_id}_transcript.json`)
- `GET /api/transcribe/resume/{file_id}` detects partial transcripts from interrupted sessions
- Robust frontend fallback: if the `done` SSE event is lost, accumulated segments are used automatically
- Previous checkpoint/resume system for DSP pipeline preserved from v3.1

### 🖥️ System Monitor v2 (Complete Rewrite)
- **Dual-thread architecture**: psutil (CPU/RAM/disk/net) + macmon pipe (GPU/ANE/power/thermal)
- `psutil.cpu_percent()` warmup at init eliminates zero-reading bug
- macmon continuous pipe reader: non-blocking, dedicated thread
- Atomic data merge: psutil as base dict, macmon overlay for Apple Silicon metrics
- CPU/GPU temperature display (°C) with color-coded badges and thermal pressure indicator

### ⏱️ Adaptive ETA Engine (Calibrated)
- **FIXED**: Whisper benchmark corrected from 2.5 → 90 secs/60s audio (measured on M3 MAX)
- 3-level estimation: static benchmarks → blended → full history regression
- Time shown as ranges ("15-20 min") for trustworthy UX
- "Stima → pausa → Azione" flow: estimate displayed for 2s before job starts
- Timing history persisted to disk for cross-session learning

### 🎨 Frontend & UX
- **FIXED**: Settings and About panels were invisible: panels moved inside `<main>` container
- **FIXED**: HW polling now active for ALL task types (transcription, diarization, TTS)
- Always-visible Copy & Download buttons (disabled until transcription completes)
- Transcript output area with real-time text and auto-scroll
- Version bumped to v3.5.0 across sidebar, Settings, About, landing page, and API metadata

---

## [3.1.1]: 2026-04-27

### 🔥 Non-Blocking Server Architecture (CRITICAL FIX)
- **FIXED**: Server was unresponsive during heavy processing (Whisper, diarization): all CPU-bound operations now run via `asyncio.to_thread()` so the event loop stays free
- **FIXED**: `/api/health` endpoint now responds during active transcription/processing: HW metrics are always available
- Each DSP filter step in `process_audio()` is individually threaded for maximum responsiveness

### 📡 Streaming Transcription (NEW)
- **NEW**: `POST /api/transcribe/stream`: Server-Sent Events (SSE) endpoint that streams segments in real-time
- Text appears incrementally in the UI as Whisper processes each audio segment
- No more waiting 10+ minutes with a blank screen: see results within seconds of starting
- **NEW**: `GET /api/transcribe/resume/{file_id}`: check for partial transcripts from interrupted sessions

### 💾 Incremental File Delivery (NEW)
- Transcripts are saved to disk after EACH segment (`{file_id}_transcript.json`)
- If the server crashes or restarts mid-transcription, the partial transcript is preserved
- Next transcription attempt detects the existing partial and can resume or use cached result
- **NEW**: Custom output filename field: choose the transcript filename before starting

### 🖥️ System Monitor v2 (REWRITE)
- **REWRITTEN**: Complete rewrite of `system_monitor.py` with proper dual-thread architecture:
  - Thread 1 (psutil): CPU/RAM/disk/net metrics every 2s with proper warmup
  - Thread 2 (macmon): Continuous pipe reader for GPU/ANE/power/thermal data
- **FIXED**: `psutil.cpu_percent()` warmup at init: no more initial zero readings
- **FIXED**: macmon pipe reading is now non-blocking: dedicated thread drains buffer continuously
- Atomic data merge: psutil as base, macmon overlay for GPU/temp/power

### 🎨 Frontend Fixes
- **FIXED**: Settings and About panels were invisible: removed `style="display:none"` inline overrides that blocked CSS `.panel.active { display: block }`
- **FIXED**: HW polling now starts for ALL activity types (transcription, diarization, TTS): not just Audio Processing
- **FIXED**: Health fetch uses `AbortController` with 3s timeout: polling doesn't stall on slow responses
- **FIXED**: ETA countdown uses server estimate as anchor: smooth decrement instead of recalculating each tick
- **NEW**: "Stima → pausa → Azione" flow: estimate shown for 2s before transcription begins
- **NEW**: Time ranges ("2-3 min") instead of exact seconds for more trustworthy UX
- Version bumped to v3.1.1 across sidebar, Settings, About, and API metadata

## [3.1.0]: 2026-04-27

### ⏱️ Adaptive Timing Engine (NEW)
- **NEW**: `timing_engine.py`: 3-level adaptive ETA system that learns from real processing times
  - **Level 1**: Static benchmarks calibrated for M3 MAX (first run fallback)
  - **Level 2**: Per-step live progress with server-side remaining time via WebSocket
  - **Level 3**: Persistent history (JSON on disk): weighted linear regression on past runs for high-accuracy estimates
- Per-step breakdown: each filter reports its estimated and actual time
- Confidence indicator: 📊 high (history-based), 📈 medium (blended), 🧮 low (benchmark only)
- API: `POST /api/estimate` (adaptive), `POST /api/estimate/operation`, `GET /api/estimate/history`

### ♻️ Checkpoint/Resume (NEW)
- **NEW**: Processing pipeline saves intermediate audio after each step to `{file_id}_checkpoints/`
- If a job is interrupted (crash, timeout, network error), resubmitting the same file resumes from the last completed step
- Checkpoint metadata (`meta.json`) tracks completed steps and last audio state
- Checkpoints are automatically cleaned up on successful job completion

### 📊 System Monitor Fix
- **FIXED**: CPU/GPU/RAM stats showing zeros: fixed `psutil.cpu_percent()` warmup and macmon JSON parsing
- **FIXED**: macmon `gpu_usage` is `[freq_mhz, pct_float]` array, not a single float: now parsed correctly
- **NEW**: CPU and GPU temperature display (°C) in processing dashboard HW panel
- **NEW**: Thermal pressure indicator (nominal/moderate/serious/critical) derived from CPU temp
- **NEW**: Color-coded temperature badges: green (normal), yellow (>80°C), red (>90°C, pulsing)
- Memory data now sourced from macmon for unified memory accuracy on Apple Silicon

### 🎯 Frontend ETA Improvements
- WebSocket handler now consumes server-side `estimated_remaining_seconds`, `eta_confidence`, `per_step_estimates`
- Initial "anchor" estimate displayed immediately when processing starts (before any step runs)
- Step counter: "step 3/8" shown alongside ETA
- Confidence badge in ETA reason text: "📊 alta precisione" / "📈 precisione media" / "🧮 stima iniziale"
- Transcription pre-fetches adaptive estimate from `/api/estimate/operation` before starting
- `etaHistory` now persisted to `localStorage`: survives page refresh for instant re-estimates

### 🔧 Backend
- Version bumped to 3.1.0 (FastAPI + health endpoint + frontend)
- Health API enriched: `cpu_temp_c`, `gpu_temp_c`, `swap_used_gb`
- `ProgressTracker` enhanced: `send_estimate()` for initial anchor, ETA fields in all progress payloads
- New files: `app/services/timing_engine.py`

---

## [3.0.0]: 2026-04-20

### ⬡ Metal GPU Acceleration
- **NEW**: Apple Metal GPU (PyTorch MPS) for Demucs music separation: up to 3x faster source separation
- **NEW**: Centralized `apple_acceleration.py` module: configures MPS, Apple Accelerate (vDSP), ARM NEON, MPS GC allocator at startup
- **NEW**: Environment auto-configuration: `PYTORCH_MPS_HIGH_WATERMARK_RATIO`, `PYTORCH_ENABLE_MPS_FALLBACK`, `PYTORCH_MPS_ALLOCATOR_POLICY`
- CTranslate2 4.7.1 ARM NEON confirmed active for faster-whisper inference
- pyannote.audio diarization already on MPS (verified)
- API: `GET /api/acceleration`: shows active hardware acceleration configuration

### 📱 Android Companion App (NEW)
- **NEW**: Native Kotlin Android worker app (`android-worker/`)
- Material 3 UI with real-time task status, connection indicator, and device stats
- HTTP server on port 8080 for receiving DSP tasks from the Mac master
- Auto-discovery: smartphone pings master via UDP on startup: zero configuration
- Supports: noise removal, studio sound, auto EQ, normalization, frequency restoration
- Compatible with Samsung S24 Ultra, Xiaomi 17 Ultra, and any Android 8+ device via Termux

### 🏁 DSP Benchmark System
- **NEW**: Built-in benchmark suite testing FFT, FIR filtering, spectral gating, and resampling
- Runs automatically at server startup (background thread, non-blocking)
- M3 Max baseline: 112 ops/s overall (FFT 264 ops/s, Resample 356 ops/s)
- API: `GET /api/benchmark`: compare Mac master vs all Edge workers
- Benchmark score displayed in processing dashboard and About panel

### 📊 Enhanced Processing Dashboard
- **NEW**: Per-core CPU heatmap (16 cells, red/yellow/green by load): shows P-cores vs E-cores activity
- **NEW**: Power consumption (watts), CPU frequency (GHz), ANE percentage, benchmark score chips
- Health API enriched: `cpu_per_core`, `cpu_freq_ghz`, `gpu_freq_ghz`, `timestamp`, `benchmark_score`
- Filter capability badges: `⬡ Metal` (green) for GPU-accelerated, `ML` (amber) for AI inference, `Edge` (cyan) for distributable

### ⚙️ Settings Panel (NEW)
- **NEW**: In-app configuration panel with 4 groups: Processing, Edge Cluster, Monitoring, AI Engine
- Settings: output format (WAV/FLAC/MP3), target LUFS, processing priority, worker timeout
- Toggle switches for auto-discovery, DSP offloading, per-core CPU display, dynamic tuning
- Whisper model size selector (base/medium/large-v3)

### ℹ️ About Panel (NEW)
- **NEW**: Comprehensive About page with architecture grid, v3.0 changelog, hardware acceleration status
- Live system info populated from `/api/health` and `/api/acceleration` endpoints
- Update instructions, license info, and credits for all open-source dependencies

### 🌐 Landing Page v3.0
- Complete redesign with cutting-edge aesthetics: animated ambient orbs, glassmorphism nav, scroll-reveal animations
- Feature cards with technology badges (Metal, AI, Edge, DSP)
- Interactive architecture diagram showing master-worker topology
- Benchmark results section with real M3 Max performance data
- Competitor comparison table: vs Adobe Podcast, Descript, Auphonic, iZotope RX 11
- CTA section with clone command and GitHub links
- Standalone HTML: deployable to Hostinger without dependencies

### 🔧 Backend
- Version bumped to 3.0.0 (FastAPI app + health endpoint)
- Sidebar version badge showing `v3.0.0 · M3 Max`
- All new files: `app/services/apple_acceleration.py`, `app/services/benchmark.py`


## [2.0.0]: 2026-04-17

### 🚀 Major: Processing Engine v2.0
- **Fixed metallic audio artifacts** across all filters
- **Noise Removal**: Capped prop_decrease at 0.85, added temporal (100ms) and frequency (500Hz) smoothing, wet/dry mixing
- **Studio Sound**: Broadcast-quality compression (25ms attack, 2:1 ratio, -18dB threshold), de-esser (6kHz -3dB), warmth boost (150Hz +1dB)
- **Specific Noise Filters**: Reduced aggressiveness for wind, static, and reverb removal
- **Speech Cleanup**: Breath removal capped at 80% with 30ms fades, improved mouth click detection
- **Super-Resolution**: Subtler harmonic blending (alpha 0.15), faster rolloff

### 🧠 AI: Ollama/Gemma Dynamic Tuning
- NEW: `get_dynamic_parameters()`: local Ollama/Gemma analyzes extracted audio features and tunes filter strength
- Heuristic fallback with 3-tier quality classification (clean/moderate/noisy)
- Safety caps: all strengths between 0.1 and 0.85

### 📊 System Monitor
- NEW: Real-time CPU, GPU, ANE, RAM, Power, Temperature monitoring
- psutil for CPU/RAM + macmon pipe for Apple Silicon GPU/ANE (no sudo)
- 60-second rolling history for sparkline charts
- API: `GET /api/system/stats`, `GET /api/system/history`

### 🌐 Edge Computing Cluster
- NEW: Turn Android smartphones into compute nodes via Termux
- Cluster manager with UDP auto-discovery and manual registration
- Parallel chunk processing with crossfade reassembly
- Automatic fallback to local processing on worker failure
- Setup script for Termux: `setup_worker.sh`
- API: `GET /api/cluster/status`, `POST /api/cluster/add`, `POST /api/cluster/remove`

### ⏱️ ETA Engine
- NEW: 16 per-filter benchmarks calibrated for M3 MAX
- ETA badges on preset cards and process button
- Live ETA refinement during processing via WebSocket

### 🌐 Landing Page
- NEW: Bilingual (EN/IT) landing page at `/landing`
- All 16+ modules detailed with technology tags
- Competitor comparison table: vs Adobe Podcast, Descript, Auphonic, iZotope RX 11

### 📦 Infrastructure
- Added `psutil`, `httpx` to requirements
- Installed `macmon` for Apple Silicon GPU monitoring
- Startup hooks for System Monitor and Cluster Manager

## [1.0.0]: 2026-04-06

### Initial Release
- 16 audio processing filters
- Whisper Large-v3 transcription
- Ollama/Gemma Smart Mode (content classification)
- Glassmorphism dark UI
- WebSocket real-time progress
- Smart presets (Podcast, Interview, Voice Memo, Music, Outdoor)
