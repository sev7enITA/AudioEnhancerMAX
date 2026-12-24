"""Opt-in stdio projection for a locally running AudioEnhancerMAX instance."""

import argparse
import json
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
TOOLS = {
    "list_model_packs": ("Read local voice production capabilities and model pack status.", {}),
    "list_batches": ("Read local batch progress and the number of failed files.", {}),
    "list_narrations": ("Read local audiobook and long narration job status.", {}),
    "plan_studio_dub": ("Read timing, voices and reviewed subtitle cues on a saved Studio revision.", {
        "project_id": {"type": "string", "pattern": "^[A-Za-z0-9_-]{1,64}$"},
        "revision": {"type": "integer", "minimum": 1},
        "scene_start": {"type": "number", "minimum": 0, "maximum": 7200},
    }),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(port: int, path: str) -> dict:
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(Request(f"http://127.0.0.1:{port}{path}", headers={"Accept": "application/json"}), timeout=12) as response:
        body = response.read(4 * 1024**2 + 1)
    if len(body) > 4 * 1024**2:
        raise ValueError("The local response exceeds the read limit.")
    return json.loads(body)


def call(port: int, name: str, arguments: dict) -> dict:
    if name == "list_model_packs":
        return _get(port, "/api/voice-production/models")
    if name == "list_batches":
        return {"jobs": [{key: value for key, value in item.items() if key != "results"}
                         for item in _get(port, "/api/batch")["jobs"]]}
    if name == "list_narrations":
        return {"jobs": _get(port, "/api/voice-production/narration")["jobs"]}
    if name == "plan_studio_dub":
        project = arguments.get("project_id")
        revision = arguments.get("revision")
        scene = arguments.get("scene_start", 0)
        if (not isinstance(project, str) or not ID.fullmatch(project) or not isinstance(revision, int)
                or revision < 1 or not isinstance(scene, (int, float)) or not 0 <= scene <= 7200):
            raise ValueError("Provide a saved project identity, revision and optional scene start.")
        query = urlencode({"revision": revision, "scene_start": scene, "source_mode": "captions"})
        result = _get(port, f"/api/studio/projects/{project}/dubbing?{query}")
        # The projection exposes workflow readiness, never script or audio content.
        for turn in result.get("turns", []):
            turn.pop("text", None)
            turn.pop("speaker", None)
        return result
    raise ValueError("Unknown local voice production tool.")


def response(message: dict, port: int) -> dict | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in message:
        return None
    identity, method = message["id"], message.get("method")
    if method == "initialize":
        result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": "audioenhancermax-voice-production", "version": "1.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": name, "description": desc, "inputSchema": {
            "type": "object", "properties": props, "additionalProperties": False,
            "required": ["project_id", "revision"] if props else [],
        }, "annotations": {"readOnlyHint": True}} for name, (desc, props) in TOOLS.items()]}
    elif method == "tools/call":
        try:
            params = message.get("params") or {}
            data = call(port, params["name"], params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}
        except (HTTPError, KeyError, TypeError, ValueError, OSError) as error:
            result = {"isError": True, "content": [{"type": "text", "text": str(error)}]}
    else:
        return {"jsonrpc": "2.0", "id": identity, "error": {"code": -32601, "message": "Method not found"}}
    return {"jsonrpc": "2.0", "id": identity, "result": result}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Serve local voice workflow status over MCP stdio.")
    parser.add_argument("--port", type=int, default=8000)
    configured = parser.parse_args(argv)
    if not 1024 <= configured.port <= 65535:
        parser.error("Enter the local AudioEnhancerMAX port from 1024 to 65535.")
    for line in sys.stdin:
        try:
            message = json.loads(line)
            reply = response(message, configured.port)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
