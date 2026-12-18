# Read-only custody case access over MCP

The bundled macOS Direct CLI can serve a single verified custody snapshot over
[MCP standard input and output](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).
This is an opt-in Labs workflow. The app does not register an MCP server.

Supply the selected local case path and independently obtained case-signer
and latest-checkpoint SHA-256 digests in the client's launch configuration.
For example, clients that use a JSON launch configuration can use:

```json
{
  "mcpServers": {
    "audioenhancermax-custody": {
      "command": "/Applications/AudioEnhancerMAX.app/Contents/MacOS/aem-custody-case",
      "args": [
        "serve-mcp", "/absolute/path/Case.aemcustodycase",
        "--expect-signer", "EXPECTED_CASE_SIGNER_SHA256",
        "--expect-checkpoint", "EXPECTED_LATEST_CHECKPOINT_SHA256"
      ]
    }
  }
}
```

The two pins are required. The server verifies the case, signed chain, and F01
audio and receipt integrity once at startup and keeps the reduced snapshot in
memory. A changed or extended case needs a new session and a new checkpoint pin.
A client can call `case_summary` or `custody_event` with a one-based ordinal.
To inspect an update, add `--from-checkpoint PREVIOUSLY_VERIFIED_SHA256` to the launch arguments. The server verifies that the earlier checkpoint belongs to the pinned history and exposes the read-only `case_delta` tool. It returns counts and any new ordinal range. Use `custody_event` to inspect individual events from that range.

Responses include a persistent `evidenceReference` for the custody event.
The `projectionReference` in an event response identifies the node in CASE/UCO
projection version 2. The server returns digests and case verification state. It excludes paths, file names,
audio, transcripts, clock values, and source or review free text. Source-signer
trust remains unconfirmed. Standard error records each successful query with the
checkpoint hash without writing into the case directory.

The CLI provides neither remote transport nor runtime access to another file or
case. The chosen MCP client controls where it processes or sends tool results.
Use a local client for a fully local workflow and grant access only to a case
whose evidence digests the client is allowed to see.
