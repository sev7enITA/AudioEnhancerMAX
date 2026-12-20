# AudioEnhancerMAX

**Restore a recording, edit it into a finished piece and keep the evidence behind the export.**

AudioEnhancerMAX is a local-first audio workstation for Apple Silicon Mac, with Companion apps for iPhone, iPad and Android. Audition cleanup on the waveform, arrange and mix clips in Studio, transcribe speech and review cuts, then check captions, compare takes blind or inspect Content Credentials before sharing.

[**Download the app**](#downloads) · [Player and listening](#player-and-listening) · [Capabilities and versions](#capabilities-and-versions) · [Remote jobs and updates](#remote-mac-jobs-and-updates) · [Audio and evidence map](#audio-and-evidence-map) · [Latest release](https://github.com/sev7enITA/AudioEnhancerMAX/releases/latest) · [Wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki)

**Experimental research project.** The software is provided as is under the [MIT License](LICENSE), without warranty. Community assistance is voluntary. Response times, fixes, maintenance and future updates are not guaranteed. [Share test feedback](https://github.com/sev7enITA/AudioEnhancerMAX/issues/new?template=research_feedback.md)

[![CI on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml?query=branch%3Amain)
[![Repository assessment on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml/badge.svg?branch=main&event=push)](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml?query=branch%3Amain)
[![SonarCloud quality gate](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=alert_status)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)
[![MIT license](https://img.shields.io/badge/license-MIT-7c3aed.svg)](LICENSE)

[![Multitrack Studio with active playback, timecode, stereo meters and two clips on the timeline](docs/images/studio-4.1.5.webp)](https://www.fabriziodegni.com/AudioEnhancerMAX/press.html#gallery-4-1-5)

*Studio during playback in Mac beta 4.1.5, build 4.1.9.*

## Studio 4.2.73 release candidate

Choose a recording input and route the timeline or streamed mix to one or more macOS outputs. The contextual toolbar brings the right commands forward while you record, edit, mix or export. Studio also adds reversible reset, precise editing, revision-linked measurements and audited CSV/JSON exchange.

[4.2.73 release notes](releases/RELEASE_NOTES_v4.2.73.md) · [What's new in Studio](https://www.fabriziodegni.com/AudioEnhancerMAX/whats-new-4-2-73.html) · [Current public installers](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html)

## What's new in Mac 4.2.7 Stable

- **Review in the timeline.** Edit cues and word timings alongside the tracks. Source-linked timings follow clip cuts. Persistent undo and redo let you revisit changes after reopening a project.
- **Export with evidence.** Previous preflight findings remain visible with their revision and format. Rerun the check after edits, then export audio, subtitles and reports from one panel. The subtitle report links its results to the exported bytes by SHA-256.
- **Share a verifiable history.** A signed activity register and revision approvals travel with the file identity. Verify signatures and inspect signer trust offline. Authenticated pod synchronization remains a pilot.
- **Work faster on Mac.** Use clip and cue context menus or turn contextual tips off. The direct Mac build adds read-only Finder Quick Actions for audio inspection and SHA-256.

[Stable Mac download and checksum](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.2.7) · [Official site overview](https://www.fabriziodegni.com/AudioEnhancerMAX/#whats-new-427) · [Studio workflow and governance evidence](https://github.com/sev7enITA/AudioEnhancerMAX/wiki/Studio-4.2.7)

## Player and listening

| Listening surface | Controls and purpose | Version evidence |
| --- | --- | --- |
| **Signal player** | Play, pause, stop, zoom and read elapsed time and duration. Switch between the original and the processed waveform. | Present by [2.0.0 source](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v2.0.0/frontend/index.html) |
| **Same-position comparison** | Scrub the waveform, preview an excerpt and switch Original/Revision at the same point. Optional level matching adjusts listening levels while preserving the chosen export level. Transcript cuts map source time to the rendered audio. | [4.0 Mac beta](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.0.0-beta.1) |
| **Multitrack Studio** | Play the mix, move the playhead, monitor live stereo levels and use the timecode while trimming, splitting, crossfading or automating gain. | [4.1.5 Mac beta](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.5-beta.1) · [Mac App Store 4.1.18](releases/APP_STORE_2026-12-04.md) |
| **Blind A/B** | Audition two versions under anonymous labels and record your preference. Review Deck binds a listening decision to a delivery result. Review Desk also supports caption, chapter and clip review. | [3.7.0 candidate, build 3.7.2](CHANGELOG.md#app-store-candidate-build-372-2026-08-15) · [Review Desk on Mac 4.1.16](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.16-beta.1) and [Android 4.1.9](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.9-mobile-beta.1) |
| **Companion waveform** | Trim and audition a selection on mobile. Companion beta documents same-position comparison and playback matching. The iPhone and iPad release includes waveform editing, gain and fades. | [Companion 4.0 beta](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.0.0-beta.1) · [iPhone and iPad 1.0](releases/APP_STORE_2026-12-04.md#companion-10) |

[Full player controls and release evidence](docs/capabilities-and-versions.md#player-waveform-and-listening) · [See the Companion in action](https://www.fabriziodegni.com/AudioEnhancerMAX/companion.html#overview-video)

## Workflow

```mermaid
flowchart LR
    Import["Import a recording"] --> Edit["Clean and edit"]
    Edit --> Review["Review and compare"]
    Review --> Export["Export and verify"]
    Review -. "Revise" .-> Edit
```

| Step | In the app |
| --- | --- |
| **Import** | Open a recording for cleanup or add clips to Studio for a multitrack edit. |
| **Edit** | Reduce noise, adjust levels or transcribe speech. Review proposed transcript edits before rendering. |
| **Review** | Compare versions by ear, check caption timing, and mark chapters or a clip range in Review Desk. |
| **Deliver** | Export the audio and the caption or review files you need. Use SHA-256 and inspect embedded Content Credentials where available. |

[Open the Review Desk screenshot](docs/images/review-desk-4.1.16.jpg) · [Review Desk guide](https://github.com/sev7enITA/AudioEnhancerMAX/wiki/Audio-and-review-workflows) · [Content Credentials demo and WAV samples](https://www.fabriziodegni.com/AudioEnhancerMAX/cai-ecosystem.html) · [CAI Ecosystem Explorer](https://contentauthenticity.org/ecosystem-explorer)

| Clean | Studio | Verify |
| --- | --- | --- |
| [![Audio cleanup with waveform and processing controls](web/img/workflows/clean.webp)](web/img/workflows/clean.webp) | [![Project Studio with voice and music tracks](web/img/workflows/studio.webp)](web/img/workflows/studio.webp) | [![Media verification with credential and SHA-256 results](web/img/workflows/verify.webp)](web/img/workflows/verify.webp) |

Screenshots from macOS development build 4.2.20 using demo media. [Explore the workflows on the official site](https://www.fabriziodegni.com/AudioEnhancerMAX/#workflow-previews).

## Capabilities and versions

| Area | What you can do | Version evidence |
| --- | --- | --- |
| **Audio restoration** | Start with a preset for a podcast, interview, voice memo, music or outdoor recording. Reduce noise, wind or reverb, then adjust EQ, loudness and dynamics. | [1.0.0 filter suite](CHANGELOG.md#100-2026-04-06) · [2.0.0 restoration updates](CHANGELOG.md#200-2026-04-17) |
| **Smart Enhance and speech editing** | Read the measured reasons for the suggested processing profile. Audition and approve transcript-linked cuts or mutes before rendering a new file. | [3.7.0](CHANGELOG.md#370---2026-08-14) |
| **Transcription and subtitles** | Run Whisper locally, review word timings and export TXT, SRT, WebVTT or JSON. Streaming shows partial results as they arrive. | [1.0.0 transcription](CHANGELOG.md#100-2026-04-06) · [3.1.1 streaming and incremental saves](CHANGELOG.md#311-2026-04-27) |
| **Narration and Music brief** | Generate speech with an available voice engine, schedule narration by scene, or draft structured music prompts and separate lyrics. | [3.9.0 Music brief](releases/RELEASE_NOTES_v3.9.0.md) · [4.1.17 timed narration](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.17-beta.1) |
| **Delivery and evidence** | Check loudness, estimated true peak, clipping and format. Keep the report, edits and available review evidence with the exported revision. | [3.7.0 candidate, build 3.7.2](CHANGELOG.md#app-store-candidate-build-372-2026-08-15) · [3.8.0 revision binding](releases/RELEASE_NOTES_v3.8.0.md) |
| **Content Credentials** | Inspect supported files locally. Read integrity and signer trust separately, and check a known SHA-256 or a linked report where supported. Supported direct Mac releases can sign exports with a configured identity. | [3.9.1 signing beta](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v3.9.1) · [4.1.0 verification beta](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.0-beta.1) |
| **Mobile pairing and compute** | Send selected media from a compatible Companion to a paired Mac. For supported processing jobs, configure trusted Android worker nodes separately. | [2.0.0 edge cluster](CHANGELOG.md#200-2026-04-17) · [4.0 Companion pairing beta](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.0.0-beta.1) |

[Detailed capability catalog](docs/capabilities-and-versions.md) · [Full changelog](CHANGELOG.md)

## Audio and evidence map

```mermaid
flowchart LR
    Audio["Source audio"] -->|render produces| Revision["Rendered revision"]
    Transcript["Transcript"] -->|anchors| Edits["Edit decisions"]
    Edits -->|guide| Revision
    Revision -->|encodes as| Export["Exported audio"]
    Export -->|identified in| Report["Processing report"]
    Export -.->|can carry| Credential["Content Credentials"]
    Credential -.->|can reference digest of| Report
    Listening["Listening decision"] -->|can accompany| Capsule["Project Capsule"]
    Report -->|can accompany| Capsule
```

[Revision and delivery guide](docs/revision-delivery.md) · [Content Credentials samples](https://www.fabriziodegni.com/AudioEnhancerMAX/cai-ecosystem.html)

### AudioEnhancerMAX in the official project graph

[![Official connections map focused on AudioEnhancerMAX, highlighting local and human control and MakeMyVoice](docs/images/connections-audioenhancermax.webp)](https://www.fabriziodegni.com/connections/?project=audioenhancermax)

The project map relates AudioEnhancerMAX to local and human control through reversible editing, and to MakeMyVoice through human review of audio changes. [Open the interactive graph](https://www.fabriziodegni.com/connections/?project=audioenhancermax)

## Remote Mac jobs and updates

- **Run a job on a paired Mac.** With a compatible direct Mac beta on the same trusted Wi-Fi, Companion can send selected audio, start a processing job, follow its status and retrieve the result and its matching report. For local editing on the phone, use Companion Studio.
- **Update by channel.** Apple editions use the App Store. Direct Mac builds use the release DMG. Android Companion beta introduced signed in-app update checks and user-confirmed APK installation. For **4.1.10 beta build 24**, download the signed APK from the release page because the published build is missing the verification key for its in-app updater.

[Pairing, remote jobs and update instructions](docs/companion-remote-and-updates.md) · [Companion guide](https://www.fabriziodegni.com/AudioEnhancerMAX/companion.html)

## Downloads

| Platform | Channel | Version | Requirements |
| --- | --- | --- | --- |
| Mac | Direct stable | [4.2.7, build 4.2.8](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.2.7) | Apple Silicon, macOS 13+ |
| Mac | App Store | [4.1.18, build 4.1.22](https://apps.apple.com/app/audioenhancermax/id6791591803) | Apple Silicon, macOS 13+ |
| Mac | Direct beta | [4.1.17, build 4.1.21](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.17-beta.1) | Apple Silicon, macOS 13+ |
| iPhone and iPad | App Store | [Companion 1.0](https://apps.apple.com/app/audioenhancermax-companion/id6839935301) | iOS or iPadOS 17+ |
| Android | Direct beta | [Companion 4.1.10, build 24](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.10-mobile-beta.1) | Android 8+ |
| Mac | Earlier direct stable | [3.9.0, build 3.9.2](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v3.9.0) | Apple Silicon, macOS 13+ |

Linux desktop is in development. The Ubuntu QEMU pilot has run and testing on physical x86-64 hardware is underway. Public installers are pending. [Linux status](https://www.fabriziodegni.com/AudioEnhancerMAX/linux.html)

[Downloads and SHA-256 checksums](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html) · [App Store release notes](releases/APP_STORE_2026-12-04.md) · [GitHub release archive](https://github.com/sev7enITA/AudioEnhancerMAX/releases) · [SourceForge mirror](https://sourceforge.net/projects/audioenhancermax/files/)

[Open Source Alternative directory](https://opensourcealternative.dev/) (listing verification).

## Repository quality

[![SonarQube reliability rating](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=reliability_rating)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)
[![SonarQube security rating](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=security_rating)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)
[![SonarQube maintainability rating](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=sqale_rating)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)
[![SonarQube duplicated lines](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=duplicated_lines_density)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)

These four measures describe the full source snapshot analyzed on `main`. The Quality Gate above applies the configured thresholds to new code. The latest CI run summary shows measured Python statement and branch coverage. [How to read the evidence](docs/repository-quality.md) · [CI runs on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml?query=branch%3Amain+event%3Apush)

## Documentation

| I want to | Start here |
| --- | --- |
| Install or use the apps | [Wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki) · [Mac installation and packaging](docs/macos-app.md) · [Companion guide](https://www.fabriziodegni.com/AudioEnhancerMAX/companion.html) |
| Run from source or contribute | [Getting started](docs/getting-started.md) · [Source release identity](app/release.py) · [Developer onboarding](docs/developer-onboarding.md) · [API](docs/api.md) |
| Explore the workflows | [Capabilities and versions](docs/capabilities-and-versions.md) · [Music brief assistant](docs/music-brief-assistant.md) · [Troubleshooting](docs/faq.md) |
| Pair an Android compute worker | [Trusted LAN and HTTPS setup](docs/edge-computing.md) |
| Check project quality | [Tests, static analysis, and triage](docs/repository-quality.md) · [Actions](https://github.com/sev7enITA/AudioEnhancerMAX/actions) |

<details>
<summary>Source architecture</summary>

```mermaid
flowchart TD
    UI["Browser UI or macOS shell"] --> API["Local FastAPI service"]
    API --> Audio["DSP and local transcription"]
    API --> Output["Local files and reports"]
    API -.-> TTS["Online speech synthesis"]
    API -.-> Worker["Trusted Android LAN worker"]
```

Dotted paths mark optional connections. [API reference](docs/api.md) · [Data flow](docs/ai-governance.md)

</details>

## Transparency and AI Governance

Core audio processing runs locally. Optional LAN workers receive audio chunks over certificate-verified HTTPS. When you generate speech with an Edge Neural voice, AudioEnhancerMAX sends the text to be spoken and voice settings to Microsoft's online speech service. The service returns synthesized audio. Local AI runtimes and personal voices have separate setup requirements. [Data flow and AI governance](docs/ai-governance.md)

## Community feedback

Feedback is optional. Opening a form takes you to GitHub so you can review your text before submitting it. Include what you tried, your version and build, and where you got stuck. GitHub issues are public. Use a synthetic or redacted example and keep private recordings and pairing details out of attachments.

[Share test feedback](https://github.com/sev7enITA/AudioEnhancerMAX/issues/new?template=research_feedback.md) · [Report a reproducible bug](https://github.com/sev7enITA/AudioEnhancerMAX/issues/new?template=bug_report.md) · [Browse existing issues](https://github.com/sev7enITA/AudioEnhancerMAX/issues) · [Contributing](CONTRIBUTING.md)

[Changelog](CHANGELOG.md) · [Roadmap](https://www.fabriziodegni.com/AudioEnhancerMAX/roadmap.html) · [MIT License](LICENSE)
