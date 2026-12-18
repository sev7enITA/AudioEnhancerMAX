# Local speech screening research

The macOS Direct research command measures uncalibrated model scores on the
original file. It uses a fixed local Nes2Net ONNX artifact. The app supplies
ONNX Runtime and Silero voice activity detection. Obtain the optional model
separately and keep it on a local disk.

| Artifact | Expected value |
| --- | --- |
| Publisher repository | `SpeechAntiSpoofingBenchmarks/Nes2Net` |
| Pinned repository revision | `8a5808563fc53dd3f762083fb1cef28115fed939` |
| File | `nes2net.onnx`, 1,264,877,684 bytes |
| SHA-256 | `3a01b306b760d950d52f2af54ceab40346ea06fe5ed9eaefa997071cfcaae41b` |

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX --speech-screening \
  '/local/path/Recording.wav' --language en --model '/local/path/nes2net.onnx'
```

The command runs in the app's offline macOS profile and reads WAV, FLAC, MP3
and M4A. It first obtains the original file SHA-256 and then scores full
4.0375-second blocks within the first 30 seconds. Each submitted block needs
1.5 seconds of speech according to the local activity detector. Input
language is supplied by the operator. Italian and other languages abstain
at this stage, pending independent coverage evidence.

The JSON report binds the original bytes, decoder scope, proposed speech
windows, model and voice-activity hashes, runtime and observed logit. A logit
is a model output. Quantifying errors and establishing decision thresholds
require independent labelled datasets by language and codec, and human
adjudication remains pending. Authenticated provenance and source authenticity
are separate evidence tasks. The model weights, training corpus and speech
files stay outside the app distribution.

[Publisher model card and benchmark scope](https://huggingface.co/SpeechAntiSpoofingBenchmarks/Nes2Net/tree/8a5808563fc53dd3f762083fb1cef28115fed939)
