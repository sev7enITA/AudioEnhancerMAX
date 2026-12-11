# AudioEnhancerMAX

**Clean up recordings, edit and transcribe speech, and review the result before you publish.**

AudioEnhancerMAX is a local-first audio workstation. The Mac app includes multitrack Studio, caption and A/B review, and Content Credentials verification. Companion brings selected editing and review workflows to mobile.

[**Download the app**](#downloads) · [See the workflow](#workflow) · [Latest release](https://github.com/sev7enITA/AudioEnhancerMAX/releases/latest) · [Wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki) · [Contributing](CONTRIBUTING.md)

[![CI on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml?query=branch%3Amain)
[![Repository assessment on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml/badge.svg?branch=main&event=push)](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml?query=branch%3Amain)
[![SonarCloud quality gate](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=alert_status)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)
[![MIT license](https://img.shields.io/badge/license-MIT-7c3aed.svg)](LICENSE)

[![Review Desk showing caption issues, chapter tools and a blind A/B listening panel](docs/images/review-desk-4.1.16.jpg)](https://www.fabriziodegni.com/AudioEnhancerMAX/release-4.html)

*Review Desk in the 4.1 series, shown with sample captions.*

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

[Review Desk guide](https://github.com/sev7enITA/AudioEnhancerMAX/wiki/Audio-and-review-workflows) · [Content Credentials demo and WAV samples](https://www.fabriziodegni.com/AudioEnhancerMAX/cai-ecosystem.html) · [CAI Ecosystem Explorer](https://contentauthenticity.org/ecosystem-explorer)

## Downloads

| Platform | Channel | Version | Requirements |
| --- | --- | --- | --- |
| Mac | App Store | [4.1.18, build 4.1.22](https://apps.apple.com/app/audioenhancermax/id6791591803) | Apple Silicon, macOS 13+ |
| Mac | Direct beta | [4.1.17, build 4.1.21](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.17-beta.1) | Apple Silicon, macOS 13+ |
| iPhone and iPad | App Store | [Companion 1.0](https://apps.apple.com/app/audioenhancermax-companion/id6839935301) | iOS or iPadOS 17+ |
| Android | Direct beta | [Companion 4.1.10, build 24](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.1.10-mobile-beta.1) | Android 8+ |
| Mac | Earlier direct stable | [3.9.0, build 3.9.2](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v3.9.0) | Apple Silicon, macOS 13+ |

Linux desktop is in development. The Ubuntu QEMU pilot has run and testing on physical x86-64 hardware is underway. Public installers are pending. [Linux status](https://www.fabriziodegni.com/AudioEnhancerMAX/linux.html)

[Downloads and SHA-256 checksums](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html) · [App Store release notes](releases/APP_STORE_2026-12-04.md) · [GitHub release archive](https://github.com/sev7enITA/AudioEnhancerMAX/releases) · [SourceForge mirror](https://sourceforge.net/projects/audioenhancermax/files/)

## Documentation

| I want to | Start here |
| --- | --- |
| Install or use the apps | [Wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki) · [Mac installation and packaging](docs/macos-app.md) · [Companion guide](https://www.fabriziodegni.com/AudioEnhancerMAX/companion.html) |
| Run from source or contribute | [Getting started](docs/getting-started.md) · [Source release identity](app/release.py) · [Developer onboarding](docs/developer-onboarding.md) · [API](docs/api.md) |
| Explore the workflows | [Feature guide](docs/features.md) · [Music brief assistant](docs/music-brief-assistant.md) · [Troubleshooting](docs/faq.md) |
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

[Changelog](CHANGELOG.md) · [Roadmap](https://www.fabriziodegni.com/AudioEnhancerMAX/roadmap.html) · [MIT License](LICENSE)
