# Data-minimized audio delivery in Project Studio

In the Export panel, open **Data-minimized audio**, enter the start and end of the range to silence, and create the delivery. Studio renders a separate 48 kHz stereo PCM24 WAV from the current saved revision and silences both channels. The input files and saved timeline remain intact. The UI accepts one interval per export. The local API accepts up to sixteen and merges overlapping intervals.

The start and end are rounded outward to sample-frame boundaries. Studio checks the written file for the expected PCM header and exact byte extent, then reads every selected frame back to verify silence. The player in the Export panel previews the exact verified file. Listen before forwarding it because other intervals can still contain sensitive audio.

## Shareable report and internal evidence

Use **Shareable report** for a recipient. It contains the SHA-256, audio format and frame count, the scope of the technical checks, and the pending content-review status. Compare the recipient file's SHA-256 with that value. A match confirms they have the file described by the report. The SHA-256 alone establishes file equality with the receipt, while the origin of the receipt depends on the transfer channel.

**Internal evidence** additionally records the project and revision, the exact sample ranges, and the input hashes. Keep it with the original project for traceability. The report copies omit dialogue scripts, clip labels and project names. Automatic sensitive-content discovery and human approval of the remaining audio are outside the technical check.
