# Studio AudioSeal export pilot

Render the current project as WAV and choose **Mark generated speech** in
Project Studio's Export panel. Studio creates a separate WAV and unsigned
report. The operation targets mix windows containing locally generated
Dialogue speech. It applies the mark to the mix in those windows, which can
include concurrent audio. Regions outside the windows retain their original
PCM samples. Studio records short generated regions that cannot be marked in
the pilot. A delivery can mark up to 60 seconds of generated speech.

Install both optional ONNX artifacts in the app's local `models` directory.
These are the MIT-licensed ONNX exports distributed in the pinned
[synath/audioseal-onnx snapshot](https://huggingface.co/synath/audioseal-onnx/tree/aacb1186bedc8118960e5ce8a7849861bf9a4c6c).
The app checks both files by size and SHA-256 before use. The generator produces
an already marked waveform at its model sample rate. Studio applies only the
difference when it returns to the original stereo WAV sample rate.

| Install as | Source file | Expected SHA-256 |
| --- | --- | --- |
| `audioseal-generator.onnx` | `audioseal_generator_16bits.onnx` | `3b3211e0fb4cf513c9da0f4e45d523cf434426902ea9a78a16c68b33d224cf32` |
| `audioseal-detector.onnx` | `audioseal_detector_16bits.onnx` | `3ff3991c4bf4426c5aed8b122610833cb4cd7e02535d6edeae6380199f809ca2` |

The report links the saved revision, source WAV, processing report, marked WAV
and model digests. It compares AudioSeal detector measurements before and
after in each targeted interval and checks PCM outside those intervals.
The fixed 16-bit marker carries no project or voice metadata. Listen to the
separate derivative before sharing. Signal robustness and false positives
across editing, re-encoding and real recordings require separate validation.

[Meta AudioSeal method and licensing](https://github.com/facebookresearch/audioseal)

In Verify, enable **Include the experimental AudioSeal signal measurement** and
enter a start time before selecting a PCM WAV. The report binds the requested
time and exact source frame range to the SHA-256 of the entire received WAV.
Each measurement covers up to 10 seconds and requires at least one second of
audio. Leave the start time blank to analyze the beginning of a supported media
file. The result is a signal measurement within the recorded range.
