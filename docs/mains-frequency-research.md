# Experimental mains frequency observations

In **Verify C2PA**, choose a nominal frequency before opening a file. The
optional local measurement scans the decoded mono prefix of the first audio
track. It looks for a narrow component near the selected 50 or 60 Hz nominal
and its second harmonic. Each eight-second window reports a frequency or an
abstention. Broad noise, a stronger out-of-band tone or disagreement between
harmonics can produce abstentions.

The unsigned verification report binds the result to the original file's
SHA-256. It records the scope, method, frequency band, window length,
observations and reasons for abstention. Each reported value is a spectral
measurement. Establishing grid, region, time, recording authenticity or editing
history requires separate evidence.

## Compare an authorized grid reference

After an observed result, open **Mains frequency observations** and select a
UTF-8 CSV with the header `reference_seconds,frequency_hz`. Use strictly
increasing relative seconds and frequencies around the selected nominal
frequency. Specify which reference time corresponds to time zero in the
recording. The app compares each observed window midpoint at that offset
using linear interpolation when neighboring reference samples are within two
seconds. Windows outside the reference range or in wider gaps abstain.

The local browser report records the exact reference CSV SHA-256, offset,
paired windows and frequency residuals in millihertz. The origin of the
reference remains unconfirmed. Compare only a reference supplied with
independent provenance and review the residuals before drawing conclusions.
The app leaves the source audio unchanged.

The research is informed by the
[ENFSI best-practice manual for digital audio authenticity](https://enfsi.eu/wp-content/uploads/2026/01/FSA-BPM-002_Digital-Audio-Authenticity-Analysis-FIXED.pdf)
and the [SWGDE ENF discussion paper](https://www.swgde.org/documents/published-complete-listing/09-a-001-swgde-electric-network-frequency-discussion-paper/).
