# WAV structure in Verify

Verify a received WAV in the app to inspect its top-level RIFF/WAVE structure. The report lists chunk identifiers, offsets, declared payload lengths, expected padding, numeric format fields, the broadcast extension version when present, and bytes outside the RIFF extent. It records malformed bounds and incomplete coverage separately from the received-file hash, C2PA and decoded audio measurements.

The first version maps up to 256 top-level little-endian RIFF chunks. It skips nested payloads, retains no broadcast extension free text, and does not interpret RF64, RIFX, FLAC, MP3 or MP4 structures. A mapped layout establishes coverage of the specific checks in the report. BWF conformance and media authenticity require separate evidence.

The local baseline comparison reads a previously saved WAV verification report and lists changes in observed format fields, offsets and chunk lengths. A matching layout does not establish a byte match. Use the separately presented file SHA-256 for that.

References: [Microsoft RIFF services](https://learn.microsoft.com/en-us/windows/win32/multimedia/resource-interchange-file-format-services), [EBU Tech 3285 v2](https://tech.ebu.ch/docs/tech/tech3285.pdf).
