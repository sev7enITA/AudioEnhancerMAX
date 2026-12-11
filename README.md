# AudioEnhancerMAX

A local-first audio workstation for cleaning up recordings, editing speech, transcribing audio, and reviewing files before publication. The Mac app combines local audio processing with multitrack Studio and Review Desk. Companion brings selected editing, verification, and review tools to mobile.

[Latest release](https://github.com/sev7enITA/AudioEnhancerMAX/releases/latest) · [Downloads](#downloads) · [Wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki) · [Changelog](CHANGELOG.md) · [Roadmap](https://www.fabriziodegni.com/AudioEnhancerMAX/roadmap.html) · [Contributing](CONTRIBUTING.md)

[![CI on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/ci.yml?query=branch%3Amain)
[![Repository assessment on main](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml/badge.svg?branch=main&event=push)](https://github.com/sev7enITA/AudioEnhancerMAX/actions/workflows/repository-assessment.yml?query=branch%3Amain)
[![SonarCloud quality gate](https://sonarcloud.io/api/project_badges/measure?project=sev7enITA_AudioEnhancerMAX&metric=alert_status)](https://sonarcloud.io/dashboard?id=sev7enITA_AudioEnhancerMAX)
[![MIT license](https://img.shields.io/badge/license-MIT-7c3aed.svg)](LICENSE)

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

## What you can do

- **Clean and edit** recordings with noise reduction, EQ, loudness normalization, and reviewable speech edits.
- **Transcribe and narrate** with local Faster-Whisper or optional text-to-speech engines. Export captions as SRT or WebVTT.
- **Review and deliver** with caption checks, chapter markers, A/B listening, and file hashes in the supported editions.
- **Verify Content Credentials** on supported editions. Check separate integrity and trust results and export a verification report. [CAI Ecosystem Explorer](https://contentauthenticity.org/ecosystem-explorer) · [WAV samples and demonstration](https://www.fabriziodegni.com/AudioEnhancerMAX/cai-ecosystem.html)

## Documentation

| I want to | Start here |
| --- | --- |
| Install or use the apps | [Wiki](https://github.com/sev7enITA/AudioEnhancerMAX/wiki) · [Mac installation and packaging](docs/macos-app.md) · [Companion guide](https://www.fabriziodegni.com/AudioEnhancerMAX/companion.html) |
| Run from source or contribute | [Getting started](docs/getting-started.md) · [Source release identity](app/release.py) · [Developer onboarding](docs/developer-onboarding.md) · [API](docs/api.md) |
| Explore the workflows | [Feature guide](docs/features.md) · [Music brief assistant](docs/music-brief-assistant.md) · [Troubleshooting](docs/faq.md) |
| Pair an Android compute worker | [Trusted LAN and HTTPS setup](docs/edge-computing.md) |
| Check project quality | [Tests, static analysis, and triage](docs/repository-quality.md) · [Actions](https://github.com/sev7enITA/AudioEnhancerMAX/actions) |

## Transparency and AI Governance

Core audio processing runs locally. Optional LAN workers receive audio chunks over certificate-verified HTTPS. When you generate speech with an Edge Neural voice, AudioEnhancerMAX sends the text to be spoken and voice settings to Microsoft's online speech service. The service returns synthesized audio. Local AI runtimes and personal voices have separate setup requirements. [Data flow and AI governance](docs/ai-governance.md)

## License

AudioEnhancerMAX source is available under the [MIT License](LICENSE).
