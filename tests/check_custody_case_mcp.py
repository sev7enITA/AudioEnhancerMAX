"""Run against the signed native CLI and its disposable custody fixture on macOS."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid5


def fingerprints(root):
    return {path.relative_to(root): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file()}


def request(message_id, method, params=None):
    value = {"jsonrpc": "2.0", "method": method}
    if message_id is not None:
        value["id"] = message_id
    if params is not None:
        value["params"] = params
    return json.dumps(value, separators=(",", ":"))


def check(executable, fixture):
    fixture = Path(fixture).resolve()
    case = Path((fixture / "CasePath.txt").read_text().strip())
    proof = json.loads((fixture / "VerifiedCase.json").read_text())
    control = [
        "--expect-signer", proof["caseSignerSHA256"],
        "--expect-checkpoint", proof["latestCheckpointSHA256"],
    ]
    baseline = fingerprints(fixture)
    command = [executable, "serve-mcp", str(case)]
    inputs = [
        request(1, "tools/list"),
        request(2, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                 "clientInfo": {"name": "local-qa", "version": "1"}}),
        request(None, "notifications/initialized"),
        request(3, "tools/list"),
        request(4, "tools/call", {"name": "case_summary"}),
        request(5, "tools/call", {"name": "custody_event", "arguments": {"ordinal": 2}}),
        request(6, "tools/call", {"name": "case_summary", "arguments": {"case": "/private/path/not-authorized"}}),
        request(7, "tools/call", {"name": "custody_event", "arguments": {"ordinal": True}}),
        request(8, "tools/call", {"name": "custody_event", "arguments": {"ordinal": 4}}),
        request(9, "tools/call", {"name": "append", "arguments": {"path": "/private/path/not-authorized"}}),
        request(10, "resources/read", {"uri": "file:///private/path/not-authorized"}),
        request(11, "tools/call", {"name": "custody_event", "arguments": {"ordinal": 1.5}}),
        "{invalid JSON",
    ]
    completed = subprocess.run(command + control, text=True, input="\n".join(inputs) + "\n",
                               timeout=15, capture_output=True, check=True)
    responses = {reply["id"]: reply for reply in map(json.loads, completed.stdout.splitlines())}
    assert sorted(key for key in responses if key is not None) == list(range(1, 12))
    assert responses[1]["error"]["code"] == -32002
    assert responses[2]["result"]["protocolVersion"] == "2025-11-25"
    assert responses[2]["result"]["capabilities"] == {"tools": {"listChanged": False}}
    tools = responses[3]["result"]["tools"]
    assert {tool["name"] for tool in tools} == {"case_summary", "custody_event"}
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools)
    summary = responses[4]["result"]["structuredContent"]
    assert summary["evidenceReference"] == f"urn:aemax:case:{proof['caseID'].lower()}"
    assert (summary["eventsVerified"], summary["checkpointsVerified"]) == (3, 2)
    assert summary["caseSignerTrust"] == summary["checkpointPin"] == "matches"
    assert summary["sourceSignerTrust"] == "unconfirmed"
    item = responses[5]["result"]["structuredContent"]
    assert item["ordinal"] == 2 and item["evidenceReference"].endswith(":admission")
    projected = subprocess.check_output([executable, "export-jsonld", str(case)] + control)
    nodes = {node["@id"]: node for node in json.loads(projected)["@graph"]}
    acquisition = UUID(item["evidenceReference"].split(":")[-2])
    expected_projection = uuid5(UUID(proof["caseID"]), f"{acquisition}:admission")
    assert item["projectionReference"] == f"urn:aemax:case-object:{expected_projection}"
    admission = nodes[item["projectionReference"]]
    assert admission["aem:custodyEventReference"] == item["evidenceReference"]
    audio = nodes[admission["uco-action:result"][0]["@id"]]
    assert audio["uco-core:hasFacet"][0]["uco-observable:hash"][0]["uco-types:hashValue"]["@value"] == item["audioSHA256"]
    assert admission["aem:checkpointSHA256"]["@value"] == item["checkpointSHA256"]
    assert [responses[i]["error"]["code"] for i in range(6, 12)] == [-32602, -32602, -32602, -32602, -32601, -32602]
    assert responses[None]["error"]["code"] == -32700
    assert "/private/path" not in completed.stdout and str(case) not in completed.stdout + completed.stderr
    assert completed.stderr.count("Custody reader: returned ") == 2
    inputs = inputs[1:4] + [
        request(12, "tools/call", {"name": "case_delta"}),
        request(13, "tools/call", {"name": "case_delta", "arguments": {"fromCheckpoint": "0"*64}}),
    ]
    previous = hashlib.sha256((case / "Checkpoint-000001" / "Checkpoint.json").read_bytes()).hexdigest()
    data = "\n".join(inputs) + "\n"
    disabled = subprocess.run(command + control, text=True, input=data, timeout=15, capture_output=True, check=True)
    assert json.loads(disabled.stdout.splitlines()[2])["error"]["code"] == -32602
    enabled = subprocess.run(command + control + ["--from-checkpoint", previous], text=True, input=data,
                             timeout=15, capture_output=True, check=True)
    replies = {reply["id"]: reply for reply in map(json.loads, enabled.stdout.splitlines())}
    assert {tool["name"] for tool in replies[3]["result"]["tools"]} == {"case_summary", "custody_event", "case_delta"}
    delta = replies[12]["result"]["structuredContent"]
    assert delta["previousCheckpointSHA256"] == previous and delta["latestCheckpointSHA256"] == proof["latestCheckpointSHA256"]
    assert (delta["newCheckpoints"], delta["newEvents"], delta["firstNewOrdinal"], delta["lastNewOrdinal"]) == (1, 1, 3, 3)
    assert replies[13]["error"]["code"] == -32602
    assert str(case) not in enabled.stdout + enabled.stderr
    for target, pins in [
        (case, control[:2]),
        (case, control[:-1] + ["0" * 64]),
        (fixture / "Previous Prefix.aemcustodycase", control),
        (fixture / "Damaged Audio.aemcustodycase", control),
        (case, control + ["--from-checkpoint", "0" * 64]),
    ]:
        rejected = subprocess.run([executable, "serve-mcp", str(target)] + pins,
                                  capture_output=True, timeout=15, input=b"")
        assert rejected.returncode and not rejected.stdout
    oversized = subprocess.run(command + control, capture_output=True, timeout=15, input=b"x" * 33000)
    assert json.loads(oversized.stdout)["error"]["code"] == -32700
    assert fingerprints(fixture) == baseline
    print("PASS pinned case summary and custody event references agree with the signed case and CASE/UCO.")
    print("PASS the delta is available only with an earlier verified pin and reports exactly one new ordinal.")
    print("PASS all path, write, resource, ordinal, missing-pin, damaged, rollback and message-limit checks.")
    print("PASS the fixture files are byte-identical after the two successful queries and rejected requests.")


if __name__ == "__main__":
    check(*sys.argv[1:])
