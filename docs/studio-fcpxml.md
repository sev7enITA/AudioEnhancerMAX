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

The local export validation checks XML against Apple's version 1.10 DTD,
resolves its relative media paths and independently verifies source trims and
digests.

## Review a returned timeline

With the original saved revision open, select **Review returned timing**.
Choose the original exchange report and the returned FCPXML 1.10 file.
Studio shows changes to placement, source trim and duration. It keeps the
original prepared sources, clip names, lanes and existing Studio processing.
The return requires the same connected clip set on the zero-based carrier and
the original relative media references. Review any rejected timeline in its
editor before attempting another return.

An explicit apply saves a new revision. The return report binds the reviewed
XML, original report, input revision, applied timing and resulting revision.
Studio's ordinary undo and clip-review rules apply. Test import and re-export
in Final Cut Pro with a recipient before relying on host-specific behavior.

[Apple FCPXML reference](https://developer.apple.com/documentation/professional-video-applications/fcpxml-reference)
