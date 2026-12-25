# AudioEnhancerMAX 4.3.1 Voice Production preview

Build 4.3.3 for Apple Silicon macOS. See [the changelog](../CHANGELOG.md#431--build-433-voice-production-development-preview).

## Studio and narration

- **Multilingual video.** In Studio, keep one imported MP4 or MOV source clip at the beginning of the timeline. Render a WAV for each language. Select the video clip, choose the language for the current WAV, and use **Add saved WAV** for the others. Saved renders from earlier revisions are accepted when they share the same source hash and timeline anchor. Use a distinct language code for each track. MP4 delivery needs local FFmpeg.
- **Document narration.** In **Text to Speech → Audiobook and long narration**, import an EPUB or an unlocked PDF with selectable text. EPUB sections follow the reading order. PDF sections follow the page order. Edit the extracted manuscript before rendering. The importer supports up to 100 sections, 16 MB input, 160,000 characters and 800 narration paragraphs. Use a text-layer PDF for scanned material.
- **Speech and background.** Install **UVR Source Separation** in **Settings → Local model packs**. In Studio, select an imported recording and choose **Extract voice and background**. The resulting assets are estimates with the same duration as the source. Sources are limited to three minutes. Keep the recording and audition the stems before using the background in a dub. The app downloads and verifies the exact 29,704,738-byte model from the [sherpa-onnx separation release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/source-separation-models).

## Optional local conversion

Configure `AEMAX_RVC_CLI` with the absolute path to the executable from an installed [RVC Project runtime](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion/blob/develop/README.md#cli-usage). Set up its supporting model files and environment for offline use. The application invokes `rvc infer` through macOS network isolation with PyTorch restricted loading enabled. Use trusted local target weights and a compatible PyTorch release.

Under the app data directory create `models/rvc/registered.json`. Enter each locally authorized target's basename and its expected SHA-256 as a JSON object. For example, register a local `narrator.pth` with `{"narrator":"<64 lowercase hex characters>"}`. Place the `.pth` alongside its registry. In Studio, expand **Convert a voice with local RVC** and confirm permission for the recording and selected target voices. A second target blends the two independently converted outputs. The app saves the result as a new asset and retains a receipt with source and model fingerprints. This adapter does not include third-party voice weights. Use isolated spoken recordings up to two minutes.

## Companion and local automation

- Pair the supported iPhone Companion with your Mac. In **Connection**, select the source or edited revision and choose **Send to Mac Studio**. Wait for the app to verify the transfer. On Mac, use **Connections → Open source in Studio**. This sends only the selected audio to the paired Mac. Recording projects and processing models stay on the Mac.
- Voice Production MCP exposes read-only tools by default. Launch the local bundled executable with `--voice-production-mcp --port 8000 --allow-resume-batch JOB_ID` or `--allow-resume-narration JOB_ID` to allow a specific saved job. Use the port from your launcher if it differs. These flags can be repeated to authorize a small set of existing jobs. No paths or arbitrary job parameters are sent to the server.
