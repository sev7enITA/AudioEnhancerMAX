# AudioEnhancerMAX Low Cut VST3 pilot

Low Cut is a native plug-in for mono and stereo VST3 hosts. The host exposes
Off, 35 Hz, 70 Hz and 100 Hz settings, output trim from −18 to +6 dB, and
bypass. The processing runs locally. The audio callback uses bounded memory and
reports zero buffered latency. The filter has a decaying response and
frequency-dependent phase.

## Build and load

Fetch the public Steinberg SDK at the pinned release used by this pilot, then
build the plug-in against that local checkout.

```sh
git clone --branch v3.8.1_build_84 https://github.com/steinbergmedia/vst3sdk.git
git -C vst3sdk submodule update --init base cmake pluginterfaces public.sdk
git -C vst3sdk rev-parse HEAD
cmake -S native/vst3 -B build/low-cut-vst3 -DVST3_SDK_DIR="$PWD/vst3sdk" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=13.0
cmake --build build/low-cut-vst3 --target aemax-low-cut validator
```

The SDK tag used here resolves to `3cdf9ca5d1f5b1b21e0a86832aa4abe55607bd96`.
The SDK’s MIT license is bundled with the plug-in. Load **AudioEnhancerMAX
Low Cut** from the host’s VST3 plug-in location. The host saves the versioned
component state with its project.

Plug-in **0.1.3, build 4** draws its editor using the AppKit window background
and responds to appearance changes. Bespoke Synth 1.3.0 loaded it through the
host’s Within process scanner with networking blocked. The external scanner
failed under that restricted profile. The native editor displayed the cutoff,
trim and bypass controls. [Bespoke Synth](https://www.bespokesynth.com/)

## Record the bounce

Export a dry input and its Low Cut bounce as mono or stereo WAV files with
identical frame count and sample rate. The receipt supports fixed settings,
with no bypass active across the bounce. Sign only the assets intended for
the handoff. The local Direct app measures the entire bounce against the
declared fixed-settings replay and requires every sample to fall within the
format tolerance.

The Bespoke check captured a dry left channel and a processed right channel
from the same signal. At 48 kHz, a 192,000-frame excerpt at 220 Hz measured
−4.873 dB with a 100 Hz cutoff and −4 dB trim. Development **4.2.57, build
4.2.58** signed the demultiplexed WAVs and verified every frame within the
PCM16 tolerance. The pilot still calls for a 30-minute audio-device check with
independently operated hosts.

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
  --low-cut-bounce sign '/local/AudioEnhancerMAX Low Cut.vst3' dry.wav wet.wav \
  --cutoff 70 --trim-db -3 --host 'Host name and version' > bounce-receipt.json

/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
  --low-cut-bounce verify bounce-receipt.json dry.wav wet.wav --expect-signer EXPECTED_SHA256
```

The receipt carries the dry and processed file hashes, the local code
signature metadata of the selected plug-in, replay error and declared host.
A replay match establishes equivalence within the measured tolerance for the
supplied files. The host label is an operator declaration. Recipients can
verify the two file hashes and compare the receipt signing key independently.
Automated host plug-in chains, host-side automation, device dropouts, and
distribution packaging each have their own acceptance checks.

[Steinberg VST3 SDK](https://github.com/steinbergmedia/vst3sdk) ·
[Spotify Pedalboard compatibility](https://spotify.github.io/pedalboard/compatibility.html)
