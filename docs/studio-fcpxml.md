# Studio FCPXML exchange

In Project Studio, open **Export → Timeline exchange** and prepare the FCPXML package.
Extract the timeline ZIP and keep `Info.fcpxml` and the `Media` folder together in
`AudioEnhancerMAX Studio.fcpxmld`. The package describes an audio timeline for
import into Final Cut Pro. The version 1.10 document uses an audio-only edit
on a 1080p25 carrier. Studio timing and source trims are represented as exact
rational 48 kHz sample times. Connected clips use separate lanes for overlaps.

The package contains the complete prepared stereo PCM24 WAVs for unmuted clips,
including source audio outside each trim. Review the WAVs and confirm sharing
rights before sending a package. A Studio cut is a placement and trim, so it
does not redact the source. Muted tracks and unused sources are excluded.
The exchange preserves editable placements and trims. Gain, automation, effects,
crossfades, captions and video do not transfer. Use a Studio WAV render for
the resulting mix.

The exchange report binds the Studio revision and document hash to each clip's
sample range, the prepared media SHA-256 digests and the XML SHA-256 digest.
The separately downloaded report adds the SHA-256 of the entire ZIP. Names
inside the package are generic. The report retains Studio identifiers for
reconciliation and carries no approval or signature.

The local validation checks XML against Apple's version 1.10 DTD, resolves its
relative media paths and independently verifies source trims and digests.
Final Cut Pro import and subsequent re-export require a recipient-host pilot.
See the [Apple FCPXML reference](https://developer.apple.com/documentation/professional-video-applications/fcpxml-reference).
