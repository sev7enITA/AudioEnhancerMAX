<div align="center">

# AudioEnhancerMAX

**On the App Store.** [AudioEnhancerMAX for Mac 4.1.18 (build 4.1.22)](https://apps.apple.com/app/audioenhancermax/id6791591803) includes local C2PA verification, Studio and Review Desk. [Companion 1.0 for iPhone and iPad](https://apps.apple.com/app/audioenhancermax-companion/id6839935301) brings on-device editing, verification and review to iOS and iPadOS 17 or later. [Release notes](releases/APP_STORE_2026-12-04.md).

**Now listed in the [CAI Ecosystem Explorer](https://contentauthenticity.org/ecosystem-explorer).** The listing covers local C2PA verification in the Mac app. [Announcement and WAV test files](https://www.fabriziodegni.com/AudioEnhancerMAX/cai-ecosystem.html) · [Watch the demo at 03:12](https://youtu.be/cWV1Nknf_Iw?t=192).

**Direct betas.** Apple Silicon Mac has the signed and notarized [4.1.17 DMG, build 4.1.21](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.17-beta.1). Android has the signed [Companion 4.1.10 APK, build 24](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.10-mobile-beta.1). Both include Review Desk export checks.

[Project wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki) · [Linux feasibility](https://www.fabriziodegni.com/AudioEnhancerMAX/roadmap.html#linux-desktop)

[App Store release guide](https://www.fabriziodegni.com/AudioEnhancerMAX/release-4-1-18.html) · [Downloads and checksums](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html) · [Release evidence](https://www.fabriziodegni.com/AudioEnhancerMAX/status.html) · [Watch the English trailer](https://www.fabriziodegni.com/AudioEnhancerMAX/release-4.html#trailer)

**Earlier release:** **[Mac 4.1.2 BETA](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.2-beta.1)** refreshes the workspace and detects acceleration on the Mac running it. [Downloads](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html#beta-4-1-2) · [C2PA test samples](https://www.fabriziodegni.com/AudioEnhancerMAX/#verify-content-4-1-2).

**Earlier release:** **[Companion 4.1.2 BETA](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.2-mobile-beta.1)** adds audio and video metadata, eligible artwork EXIF and format guidance. Android build 19 is a signed QA APK. iOS build 14 is an unsigned developer archive. [Mobile downloads](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html#mobile-updates).

**[4.1 BETA](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.0-beta.1)** brings offline C2PA, SHA-256 and audio measurements to Mac, Android and iOS. [Downloads and verification examples](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html#beta-4-1-0).

## The open-source AI audio media center

**Professional audio enhancement, transcription, TTS, monitoring, and edge processing.**<br>
**16+ processing modules · native Apple Silicon app · deterministic local Smart Enhance · reviewable speech editing · local-first core · v3.9.0**

**[AudioEnhancerMAX 4.0 BETA](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.0.0-beta.1)** is available for Apple Silicon Mac and Android. It adds a redesigned audio workspace, two-way Wi-Fi pairing and C2PA credentials linked to the exact processing report. [See the BETA source and notes](https://github.com/sev7enITA/AudioEnhancerMAX/tree/v4.0.0-beta.1). The direct stable channel is 3.9.0.

Version 3.9.0 adds a local Music brief assistant: six original presets, editable structured prompts, separate lyrics and JSON export, with optional reviewed Ollama suggestions. [Release notes](releases/RELEASE_NOTES_v3.9.0.md) · [Music brief guide](docs/music-brief-assistant.md).

[![License: MIT](https://img.shields.io/badge/License-MIT-7c3aed.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-06b6d4.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.143-10b981.svg)](https://fastapi.tiangolo.com)
[![Apple Silicon](https://img.shields.io/badge/Apple_Silicon-Native-f59e0b.svg)](#)
[![SourceForge](https://img.shields.io/badge/SourceForge-Rising_Star-ff6600.svg)](https://sourceforge.net/projects/audioenhancermax/)

[Official Website](https://fabriziodegni.com/AudioEnhancerMAX/) ·
[SourceForge](https://sourceforge.net/projects/audioenhancermax/) ·
[Roadmap](web/roadmap.html) ·
[Documentation](#documentation) ·
[Changelog](CHANGELOG.md) ·
[Contributing](CONTRIBUTING.md)

<img src="frontend/img/social-preview.png" alt="AudioEnhancerMAX social preview" width="860">

AudioEnhancerMAX turns raw recordings into cleaner, production-ready audio without requiring a cloud service for the core processing pipeline.

</div>

---

## Why It Exists

AudioEnhancerMAX is built for creators, podcasters, researchers, interviewers, and audio-heavy workflows where privacy, control, and auditability matter. It combines local DSP, AI-assisted decisions, real-time monitoring, transcription, text-to-speech, and optional Android edge workers in one FastAPI + vanilla JS application.

The stable 3.9.0 source release and direct macOS package use an app-owned AppKit/WKWebView window. The stable app retains the existing stable data location. Experimental 1 uses a separate app identity and data folder. See [macOS installation and packaging](docs/macos-app.md).

The default architecture is local-first: uploads, DSP output, timing history, and local model inference stay on the host machine unless you explicitly enable an integration that sends data elsewhere. You decide when to use local AI through Ollama/Gemma, when to offload DSP chunks to trusted devices on your LAN, and which output format to export.

AudioEnhancerMAX has also been recognized with the **SourceForge Rising Star Award** for open-source traction and community engagement.

## Highlights

| Area | What You Get |
| --- | --- |
| Music brief | Six presets, editable text prompts, separate lyrics, JSON export and optional reviewed local suggestions; no music generation |
| Audio cleanup | DeepFilterNet/noisereduce fallback, wind, buzz, static, reverb/echo, breath, mouth-click and silence handling |
| Speech editing | Non-destructive EDL for fillers, repetitions, pauses, breaths and mouth clicks, with original/proposed preview |
| Enhancement | Studio sound chain, Auto EQ, LUFS normalization, super-resolution, Demucs music preservation |
| Audio intelligence | Smart Enhance signal diagnosis, Conservative/Balanced/Maximum processing profiles, deterministic tuning and quality reports |
| Delivery | Five fixed output profiles with WAV/MP3/FLAC overrides recorded in the processing report |
| Delivery review | Local loudness/estimated-true-peak/clipping/sample-rate guidance, randomized blind A/B, and SHA-256 Project Capsules |
| Transcription | Faster-Whisper, streaming SSE delivery, TXT/SRT/VTT/JSON export, crash-resilient partial saves |
| TTS | Local Kokoro, optional Edge Neural, expressive rewrite, and named MakeMyVoice personal-voice profiles |
| Monitoring | Whole-system, SoC, and AudioEnhancer process CPU plus GPU/ANE/RAM/power/thermal data; adaptive ETA only when real progress exists |
| Edge compute | Android Kotlin worker app with HTTPS processing and UDP discovery on trusted LANs |

## Quick Start

### macOS App (Apple Silicon)

Requires Apple Silicon and macOS 13+.

| Channel | Download and status |
| --- | --- |
| Stable direct download | [3.9.0, build 3.9.2](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v3.9.0): Music brief assistant and updated dependency pins |
| Previous stable | [3.8.3, build 3.8.4](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v3.8.3): retained for rollback |
| Earlier experimental preview | [3.9.0 Experimental 1, build 3.9.1](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v3.9.0-experimental.1): separate installation and data; its Music brief feature is now part of stable 3.9.0 |
| Mac App Store | [4.1.18, build 4.1.22](https://apps.apple.com/app/audioenhancermax/id6791591803): local C2PA verification, Studio and Review Desk. [Changelog](releases/APP_STORE_2026-12-04.md#mac-4118). |

[Compare downloads](https://fabriziodegni.com/AudioEnhancerMAX/download.html) · [SourceForge mirror](https://sourceforge.net/projects/audioenhancermax/files/v3.9.0/).

**Included in the DMG:** local DSP cleanup, EQ and loudness processing, audio import/export through bundled codecs, review tools, Music brief construction and the Faster-Whisper runtime. Transcription needs a model download on first use; inference then runs locally. Ollama, its models, Kokoro, DeepFilterNet, Demucs and MakeMyVoice are optional integrations with separate requirements. Edge Neural TTS sends the entered text to Microsoft's service when explicitly selected. The broader feature table includes optional and source-only engines, not only bundled components.

**Upgrade:** quit the running stable app, then replace `AudioEnhancerMAX.app` in Applications. Existing stable data stays in Application Support. Experimental data is not automatically migrated. Copy or export Music brief drafts before closing a session.

### Run from Source

### Requirements

- Python 3.11+
- FFmpeg
- macOS Apple Silicon recommended, with Linux/Windows support for core local processing
- Ollama + Gemma model optional for editorial suggestions and expressive TTS rewrite
- Android Studio/JDK 17 or 21 optional for building the Android worker

### Install

```bash
git clone https://github.com/sev7enITA/AudioEnhancerMAX.git
cd AudioEnhancerMAX

python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### Run Locally

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

For LAN testing, bind explicitly and restrict browser origins:

```bash
export AEMAX_CORS_ORIGINS="http://192.168.1.20:8000,http://localhost:8000"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Optional AI Setup

```bash
brew install ffmpeg
brew install ollama
ollama pull gemma4:e2b
```

`gemma4:e2b` is the preferred optional model name when available; the app also auto-detects other local Gemma-family models exposed by Ollama. Smart Enhance diagnosis and DSP decisions never require Ollama: they are deterministic, local and available offline. Gemma is limited to explicitly requested editorial prose and expressive TTS rewriting.

## Optional Personal Voices

When running from source, AudioEnhancerMAX looks for MakeMyVoice in the sibling `MakeMyVoice/` project directory. Set `AEMAX_MAKEMYVOICE_ROOT` when it lives elsewhere. The adapter reads the current MakeMyVoice engine, model, version and fine-tuning target dynamically; it does not install or mutate that environment during synthesis.

```bash
export AEMAX_MAKEMYVOICE_ROOT="/absolute/path/to/MakeMyVoice"
```

## Android Edge Worker

The native Android worker lives in [android-worker](android-worker/). It exposes an HTTPS service on port `8877` and advertises itself to the master over UDP on trusted local networks. See the [edge worker setup](docs/edge-computing.md) for certificate provisioning.

```bash
cd android-worker
export JAVA_HOME="/path/to/jdk17-or-jdk21"
./gradlew assembleDebug
```

Prebuilt debug APKs are stored in [releases](releases/).

## Architecture

```mermaid
flowchart LR
    Native["AppKit + WKWebView"] --> API["Loopback FastAPI backend"]
    API --> DSP["DSP pipeline"]
    API --> STT["Whisper transcription"]
    API --> TTS["Edge/Kokoro TTS"]
    API --> VoiceAdapter["Personal-voice adapter"]
    VoiceAdapter --> MMV["MakeMyVoice runtime"]
    API --> Monitor["System monitor"]
    API --> Cluster["Cluster manager"]
    Cluster --> Android["Android edge workers"]
    DSP --> Output["Processed WAV/MP3/FLAC"]
    Output --> Review["Compliance + blind A/B"]
    Review --> Capsule["SHA-256 Project Capsule"]
    STT --> Transcript["TXT/SRT/VTT/JSON"]
```

## Transparency and AI Governance

AudioEnhancerMAX should be evaluated as a **local-first, AI-assisted tool**, not as a black-box autonomous audio editor. Processing choices remain visible in the UI, source audio is preserved, and optional external services are documented.

| Component | Data Flow | Governance Note |
| --- | --- | --- |
| Uploads and processed audio | Stored locally under `app/uploads/` and `app/outputs/` | Original files are not modified by the pipeline. |
| DSP filters | Run locally in Python, or on explicitly trusted LAN workers | Output quality depends on source material and selected settings. |
| Faster-Whisper transcription | Runs locally when dependencies and models are installed | Transcript accuracy must be reviewed for high-stakes use. |
| Audio Intelligence and Smart Enhance | Deterministic local signal analysis | Measured issues, profiles and fallback engines remain visible and auditable. |
| Ollama/Gemma editorial assistance | Optional local Ollama process | Limited to explicitly requested prose and expressive TTS rewriting; it does not control DSP parameters. |
| Precision Speech Editor | Local word timestamps and acoustic candidates | Every edit defaults to Keep, uses revisioned decisions and renders to a new file. |
| Delivery Compliance Lab | Local BS.1770 loudness method plus measured/estimated signal facts | Workflow guidance only; results are not regulatory or third-party certification. |
| Project Capsule | Local ZIP and SHA-256 manifest | Processed output and evidence are included; source audio is opt-in and off by default. |
| Kokoro TTS | Runs locally when installed | Local model availability depends on installed packages and voice assets. |
| Edge Neural TTS | Optional external service | Text is sent to Microsoft Edge TTS when this engine is selected. |
| MakeMyVoice personal voices | Optional local sibling runtime | Named profiles and defaults are owned by AudioEnhancerMAX; reference selection, cloning and approved fine-tuned models are resolved through the current MakeMyVoice runtime. Explicit voice-owner consent is required for enrollment. |
| Android edge workers | Audio chunks are sent over certificate-verified HTTPS on the LAN | Use only with devices you control and networks you trust. |
| SourceForge badge | Browser loads SourceForge badge script on public pages | This is presentation metadata, not part of the audio pipeline. |

For governance-sensitive workflows, keep the original audio, record the selected preset/options, review AI-generated transcripts, and document any external engine used for TTS or distribution.

## Security Posture

AudioEnhancerMAX is local-first software. By default, the server is documented for `127.0.0.1`, CORS is restricted to local origins, and user-controlled file IDs, download formats, versions, and preset IDs are validated before touching local storage.

Do not expose the FastAPI server directly to the public internet without adding authentication, rate limiting, storage quotas, and a reverse proxy policy.

## Documentation

- [Music brief assistant (experimental channel)](docs/music-brief-assistant.md)
- [Signal Console Design Contract](DESIGN.md)
- [Visual Design Reference](docs/design-preview.html)
- [Getting Started](docs/getting-started.md)
- [Feature Guide](docs/features.md)
- [API Reference](docs/api.md)
- [Edge Computing Setup](docs/edge-computing.md)
- [Developer Onboarding](docs/developer-onboarding.md)
- [AI Governance Notes](docs/ai-governance.md)
- Governance through product choices: [English](https://fabriziodegni.com/AudioEnhancerMAX/governance.html) / [Italiano](https://fabriziodegni.com/AudioEnhancerMAX/governance-it.html)
- [macOS App and Packaging](docs/macos-app.md)
- [v3.9.0 Release Notes](releases/RELEASE_NOTES_v3.9.0.md)
- [Previous v3.8.3 Release Notes](releases/RELEASE_NOTES_v3.8.3.md)
- [3.7.4 Delivery Review Evidence](docs/delivery-review-evidence.md)
- [v3.6-to-v3.7 Implementation Record](docs/v3.6-implementation-plan.md)
- [Troubleshooting / FAQ](docs/faq.md)
- [Translation Notes](docs/translation.md)

## Development Checks

```bash
source venv/bin/activate
python -m compileall -q app
python -m pytest -q
node --test tests/test_review_state.cjs
pip install -r requirements-dev.txt
ruff check app
bandit -r app
```

## Project Links

- GitHub: [sev7enITA/AudioEnhancerMAX](https://github.com/sev7enITA/AudioEnhancerMAX)
- Official website: [fabriziodegni.com/AudioEnhancerMAX](https://fabriziodegni.com/AudioEnhancerMAX/)
- SourceForge: [sourceforge.net/projects/audioenhancermax](https://sourceforge.net/projects/audioenhancermax/)

## License

AudioEnhancerMAX is released under the [MIT License](LICENSE).

---

<div align="center">

**AudioEnhancerMAX by Fd**<br>
The local-first audio media center for the AI era.

</div>
