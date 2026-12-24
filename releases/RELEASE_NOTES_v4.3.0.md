# AudioEnhancerMAX 4.3.0 Voice Production preview

Build 4.3.2 for Apple Silicon macOS. This development build extends the Studio project model and local voice workflow. See [the changelog](../CHANGELOG.md#430--build-432-voice-production-development-preview).

## Workflows

1. In **Studio → Dub scene**, choose Dialogue clips or reviewed subtitles. Select a language and cast. Enter the localized lines, use installed macOS translation where available or import aligned SRT. The comparison and its report are bound to the saved revision. A dub from subtitles starts as a separate, muted speech track.
2. In **Studio → Export**, select the imported video clip, render the desired mix as WAV and prepare MP4. The preview copies compatible original streams and adds one alternate AAC track. Read the report for the source, render and delivery identities.
3. In **Batch**, choose recordings, process them, and find the job again in Recent batches. In the native app, Folder intake lets you pick a folder and add stable files individually. Studio caches matching dialogue takes separately from batch recovery.
4. In **Text to Speech**, open Voice Design or Audiobook and long narration. For a designed voice, review and save a reference before using the profile. For narration, add `# Chapter title` and optional `[voice:Character]` at the start of a paragraph. Choose cast voice IDs from the narrator menu.
5. In **Text to Speech → Voice clone**, move an authorized local reference between installations with Export voice bundle and Import voice bundle. Keep the ZIP private and confirm permission to use the voice when importing.
6. In **Speech to Text**, hold the dictation button and release to transcribe. The optional native shortcut is Control–Option–Command–D. The last recording remains available for a retry. The ordinary recording transcription tool accepts optional names and phrase replacements.
7. In **Settings → Local model packs**, check pack availability before running optional features. Voice Design reuse requires both the Qwen3 VoiceDesign pack and the pinned Base model. Studio Speaker Analysis requires its separately installed weights. Subtitle suggestions require the supported host and installed Apple language packs. MP4 alternate audio and M4B assembly require local FFmpeg. Chapter WAV exports use the included runtime. Interrupted downloads for supported pinned packs can resume from verified byte ranges.

## Local automation

With AudioEnhancerMAX running, launch the bundled executable with `--voice-production-mcp --port 8000` in a stdio client. If the running application chose a different port, use the local port shown in its launch log. The server exposes read-only model, batch, narration and dub-plan tools. The dub plan projects IDs and timing without subtitle text or recordings.

## Review evidence and limits

Gemini Carbon High reviewed source clocks, immutable takes, stale approvals and interrupted outputs. Claude Opus 5.6 High reviewed the acceptance tests and media alignment. Qwen2.5 3B Instruct in LM Studio checked restart recovery, source revisions and cache integrity. These were design reviews using the public project brief. The runtime evidence comes from local tests and package checks.

The preview's video deliverable is one alternate track per MP4 export. It does not include automatic lip sync, an RVC conversion engine, a built-in music generator or a new Companion binary. Subtitle-based re-voicing uses transcript and local speech synthesis. Source material with music or room sound should use an explicitly prepared background or a Studio mix that the operator has auditioned.
