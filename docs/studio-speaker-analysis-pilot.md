# Studio Speaker Analysis pilot

Open **Studio → Analysis → Speaker analysis**. Pick a saved source and a source interval of 2 to 60 seconds. The waveform and Solo tracks share the same source clock. Speaker labels are scoped to one analysis. The optional voice-count hint accepts up to ten speakers in the interval.

- **Solo** plays original decoded speech in regions with one diarized speaker and an estimated separated signal where two overlap and can be attributed. Unresolved regions stay silent in Solo. The source remains available on the same clock.
- **F18** screens eligible single-speaker English PCM from the source window. It records raw Nes2Net output and indeterminate status. Italian, mixed languages, overlaps and short windows abstain. Review clusters and take into account room acoustics, codecs and model errors.
- **Local profiles** use a pseudonymous profile ID. Enroll with the speaker’s permission. Opt in to compare later files, listen to the result and confirm any proposed match. Similarity is a model score. The template is stored in the account’s private data folder. Removing a profile removes the template while retaining signed historical receipts.
- **Download signed audit** saves a JSON report and the decisions made in this view. The signature is by the local Studio key. It binds the source and revision hashes, frame ranges, supported models and generated WAV checksums. Confirm signer trust independently for a handoff.

## Voice attribution and evidence

With the speaker count set to Auto, Studio can merge repeat labels using local embeddings from exclusive speech. A merged group needs both a strong match and similarity across its members. Any detected coactivity blocks the merge. The signed report includes the raw-to-resolved label map and the principal decisions. The embeddings used for this step are kept in memory.

The report connects the original media, analysis, pseudonymous voices and timestamped speech intervals. A voice's Evidence ID is a SHA-256 fingerprint of the observation on that source, and the report separately binds the Solo checksum. Cross-file acoustic linking uses the optional, locally enrolled profile and a signed operator decision.

Select **Transcribe Solo** to use an installed faster-whisper model offline. Studio links the resulting words to supported intervals and timestamps them on the source clock. Unresolved regions are left out. A transcript remains machine-generated until reviewed. The audit download includes the current analysis, operator decisions and signed transcripts retrieved in this view.

## Brief overlaps

For diarized overlaps of two voices lasting at least 200 ms, Studio can use up to one second of adjacent audio on each side. The context stops at a region assigned to any other voice. Studio normalizes the level for the local separator, fits positive stem gains against the source in the overlap and writes only the samples inside the overlap to Solo. Stable single-speaker references and the attribution thresholds still apply. The signed audit records the method, context window in frames relative to the overlap start, input gain, attribution scores, stem gains and relative mix residual. When an overlap cannot be attributed or three or more voices are detected, Studio marks it unresolved.

## Local setup

Install `sherpa-onnx==1.12.40` in the direct development Python environment. In a direct macOS pilot build, set `AEMAX_STUDIO_SPEAKER_PILOT=1` during packaging to include the runtime. Put the model files under `models/studio-speakers` in the application data directory. Studio verifies the pinned SHA-256 values before using them.

| File in the model directory | Source |
| --- | --- |
| `pyannote-segment-3-int8.onnx` | `model.int8.onnx` from the [Sherpa pyannote 3.0 archive](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-segmentation-models) |
| `wespeaker_en_voxceleb_resnet34.onnx` | [Sherpa WeSpeaker ResNet34](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) |
| `mossformer2_ss_16k.onnx` | [Pinned MossFormer2 export](https://huggingface.co/iazShadow/mossformer2-ss-16k-onnx/tree/291614c7539242b840e9662f18f8b2d551255461) |
| `nes2net.onnx` | [F18 local model and scope](speech-screening-research.md) |

The pilot executes on CPU with local models. If a reviewed separation cannot be produced, the overlapping portion remains unresolved and the original stays playable. The standard app package can run its existing workflows without these optional weights.
