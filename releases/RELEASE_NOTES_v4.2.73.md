# AudioEnhancerMAX 4.2.73 for macOS

**Direct distribution candidate · build 4.2.75 · Apple Silicon**

AudioEnhancerMAX is a local audio workspace for restoration, multitrack editing, dialogue and media verification. The 4.2.73 source adds a Mac Studio workflow for choosing a recording source, routing the mix, working at precise times and reviewing how the project changed.

The [official downloads page](https://www.fabriziodegni.com/AudioEnhancerMAX/download.html) identifies the currently available installer. macOS notarization and release availability apply to the exact package advertised there.

## Record and listen with separate devices

Choose **Record…** to select a microphone or another exposed input. **View → Audio Devices…** opens the same settings. Select one or more outputs for Timeline Play and Stream Mix Preview, or follow the system default. Studio mirrors the same mix to selected outputs and supports playback while recording. A macOS Multi-Output Device is supported through the system output path.

- A microphone take starts at the playhead on a separate track and is recorded as a revision.
- Explicit input selection checks the requested device. A pending project transition blocks capture, and Studio stops recording when you leave its workspace.
- If an explicitly routed output disconnects or fails, playback stops and capture can continue.
- WebKit can request microphone access to enumerate device names. Device choices are held in the local window session. Independent hardware clocks may introduce different output delays.

Development QA on an Apple M3 Max selected MacBook Pro Speakers and BlackHole 2ch and captured a 4.073 s BlackHole loopback at 48 kHz while playing the timeline. The acoustic speaker path and latency alignment across hardware were outside that measurement.

## Studio workspace

- The macOS toolbar changes with **Record**, **Edit**, **Mix** and **Export**. On macOS versions with Liquid Glass it uses AppKit's native material. Older runtimes use a solid toolbar or the web controls.
- **New Project** opens an empty project via the toolbar or **⌘N**. **Reset View** restores the layout and zoom while preserving the playhead and the project revision. **Reset Timeline** previews the affected items and clears clips, markers and subtitles in one undoable revision, preserving source media and tracks.
- Timeline editing includes precise time entry, clip trim/split/cut/copy/paste, marker notes and progressive Undo and Redo. Zoom and scrolling are view operations. The **Index** provides an alternate route to clips and markers. **Analysis** opens a selected interval for local LUFS, true-peak and clipping measurements linked to the revision.
- Export and import editing values as CSV or JSON. Preview field changes before applying them, choose or confirm the locale for spreadsheet values and dates, and review conflicts when recovering an older revision. The import is recorded in the edit audit and remains undoable.
- **Resume Studio** reopens recent work, **Workflow Launcher** helps start a project, and the forensic profile uses **Evidence Desk**. Home previews can be hidden. **Academy** ships with the app.

## Dialogue, provenance and Experimental Labs

Project Studio can use local Dialogue takes, pronunciation dictionaries, supported expressive continuity, sound effects, timed dubbing and streaming previews. Local voice conversations and model-dependent features require compatible runtimes or voices. The relevant Lab notes record their individual requirements and test scope.

Finder and Verify workflows support locally verified copies, offline integrity/signature/trust results, and multi-source custody cases. Opt-in Studio workflows record source, revision, AI model or voice terms, and human reviewer decisions where that workflow supports them. Experimental Labs records which pilots have packaged or host evidence and which still require independent qualification.

See the [full changelog](../CHANGELOG.md), [Experimental Labs](https://www.fabriziodegni.com/AudioEnhancerMAX/experimental-labs.html), and [Feature Graph](https://www.fabriziodegni.com/AudioEnhancerMAX/feature-graph.html). Mobile companions, the Mac App Store build, and the standalone worker have separate release records.
