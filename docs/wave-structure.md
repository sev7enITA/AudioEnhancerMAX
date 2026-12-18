# WAV structure in Verify

Verify a received WAV in the app to inspect its top-level RIFF, RF64 or BW64 WAVE structure. The report lists chunk identifiers, offsets, declared payload lengths, expected padding, numeric format fields, the broadcast extension version when present, and bytes outside the declared extent. It records malformed bounds and incomplete coverage separately from the received-file hash, C2PA and decoded audio measurements.

The mapper reads up to 256 top-level chunks. For RF64 and BW64 it checks the first
`ds64` chunk, resolves 64-bit sizes and preserves their exact decimal values.
It reads the RF64 sample count and skips the reserved BW64 field at the same offset.
It reports the byte ranges of BW64 ADM chunks such as `axml` and `chna` and leaves their payloads unread.
It also skips nested payloads and excludes broadcast extension free text.
BWF and ADM conformance, decoding and media authenticity require separate checks.

For large WAVE files beyond Verify’s upload limit, use the bundled Mac Direct
command:

```sh
/Applications/AudioEnhancerMAX.app/Contents/MacOS/AudioEnhancerMAX \
  --wave-structure /local/path/long-recording.wav > layout.json
```

The command computes SHA-256 across the complete file using bounded memory,
reads structural headers without decoding the audio, and rejects a file that
changes during the check. It excludes filenames, paths, and audio from the
output. A malformed map with incomplete coverage is reported with a nonzero
exit status.

The local baseline comparison reads a previously saved WAV verification report and lists changes in observed format fields, offsets and chunk lengths. A matching layout does not establish a byte match. Use the separately presented file SHA-256 for that.

[Microsoft RIFF services](https://learn.microsoft.com/en-us/windows/win32/multimedia/resource-interchange-file-format-services) · [EBU Tech 3285 v2](https://tech.ebu.ch/docs/tech/tech3285.pdf) · [EBU Tech 3306 RF64](https://tech.ebu.ch/publications/tech3306) · [ITU-R BS.2088-2 BW64](https://www.itu.int/dms_pubrec/itu-r/rec/bs/R-REC-BS.2088-2-202511-I%21%21PDF-E.pdf)
