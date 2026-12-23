# AudioEnhancerMAX 4.2.74 Development

Build 4.2.77 is a macOS source preview of Studio Speaker Analysis. The pilot runs on the Mac and uses separately installed local models. Use the [setup guide](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.2.74-dev.2/docs/studio-speaker-analysis-pilot.md) to install the supported runtime and models.

## Analyse a recording

- In Studio, open **Analysis → Speaker analysis** and pick a saved recording. Analyse an interval of 2 to 60 seconds and optionally specify the expected voice count.
- Compare the original with source-aligned Solo tracks on a shared timeline. Studio plays original decoded speech for single-speaker intervals and can estimate two separate signals in sufficiently clear overlaps. Unresolved regions stay silent in Solo while the original stays available.
- When voice count is automatic, Studio can merge repeat labels using exclusive speech. A strong match must hold across the group. Detected coactivity blocks the merge, and the audit retains the original labels and the merge decisions.

## Review and document decisions

- Use local profiles to review possible matches across files. Enrollment requires operator action and permission from the speaker. Comparison is opt-in. Studio records a match only when the operator confirms it.
- Select **Transcribe Solo** with a local faster-whisper model installed. The resulting words use the source timeline and exclude unsupported regions. Review the machine-generated text before reuse.
- Export a signed JSON audit linking the source, project revision, voice observations, speech intervals and Solo WAV checksums. The local Studio key signs the audit. The receiving party verifies signer trust separately.
- Optional F18 screening exposes raw output for eligible single-speaker English intervals. Treat its status as indeterminate. Overlaps, short windows and languages outside the pilot can abstain.

## Fix in build 4.2.77

Overlap-window frame offsets now serialize as JSON integers when Studio signs the report. The fix covers the failure found in build 4.2.76 while analysing a synthetic two-speaker overlap.

## Availability

This release contains source code. For a signed and notarized Mac installer, use [4.2.7 Stable](https://github.com/sev7enITA/AudioEnhancerMAX/releases/tag/v4.2.7). The iPhone, iPad and Android companions have separate releases. See the [complete project changelog](https://github.com/sev7enITA/AudioEnhancerMAX/blob/v4.2.74-dev.2/CHANGELOG.md) for prior changes.
