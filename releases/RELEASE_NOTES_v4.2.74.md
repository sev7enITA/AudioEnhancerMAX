# AudioEnhancerMAX 4.2.74 Development

Build 4.2.76 is a source preview of Studio Speaker Analysis for macOS. Download the source archive below and see the [pilot setup and model requirements](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.2.74-dev/docs/studio-speaker-analysis-pilot.md).

## What you can try

- In Studio, select a source interval of 2 to 60 seconds. Compare the original with source-aligned Solo tracks and inspect overlaps. In suitable two-speaker regions, Studio can estimate separate signals. Listen to the original for unresolved sections.
- Review automatic speaker-label merges, optional local profile matches, and the decisions recorded in the signed audit. Confirm proposed cross-file matches yourself before using them.
- Use an installed faster-whisper model to transcribe a Solo track locally. The signed audit can link word timestamps to the source, speaker interval and project revision.
- Eligible single-speaker English intervals can expose raw F18 screening output with the optional model. Treat the result as indeterminate.

## Downloads and scope

This preview ships as source and requires separately installed models for the pilot. Follow the [detailed changelog](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.2.74-dev/CHANGELOG.md) for the full development history. For a signed and notarized Mac installer, use [4.2.7 Stable](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.2.7). The iPhone, iPad and Android companions have separate releases.
