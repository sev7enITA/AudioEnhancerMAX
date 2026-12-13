"""Signed, portable approvals of exact Studio exports."""
from hashlib import sha256
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services import studio_file_identity as identity

DOMAIN = "audioenhancermax.studio-approval/v1"
MAX_APPROVALS = 128
MAX_EVIDENCE_BYTES = 12 * 1024 * 1024
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Work = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    work_id: Work
    parents: list[Digest] = Field(max_length=MAX_APPROVALS)
    media_sha256: Digest
    project_id: Work
    revision: int = Field(ge=1)
    format: Literal["srt", "vtt"]
    action: Literal["approved", "official"]
    time: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
    subtitle_sha256: Digest
    report_sha256: Digest


def digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def make(key, fields, subtitles: str, report: str) -> dict:
    body = Approval.model_validate({
        **fields, "subtitle_sha256": digest(subtitles), "report_sha256": digest(report),
    }).model_dump()
    proof = identity.sign(key, [DOMAIN, body])
    node_id = sha256(identity.canonical([DOMAIN, body, proof])).hexdigest()
    return {"id": node_id, "body": body, "signature": proof, "subtitles": subtitles, "report": report}


def size_limit(nodes):
    if len(nodes) > MAX_APPROVALS or len(identity.canonical(nodes)) > MAX_EVIDENCE_BYTES:
        raise ValueError("This file exceeds the portable revision history limit.")


def verify_nodes(nodes, media_sha256: str):
    if not isinstance(nodes, list):
        raise ValueError("Invalid Studio approval history.")
    size_limit(nodes)
    represented = set()
    works = set()
    for node in nodes:
        body = verify_node(node)
        works.add(body["work_id"])
        if body["media_sha256"] == media_sha256:
            represented.add(body["work_id"])
    if works != represented:
        raise ValueError("The package contains an approval history unrelated to its media.")
    graph(nodes)
    return nodes


def verify_node(node):
    if not isinstance(node, dict) or set(node) != {"id", "body", "signature", "subtitles", "report"}:
        raise ValueError("Invalid Studio approval.")
    body = Approval.model_validate(node["body"]).model_dump()
    proof = node["signature"]
    identity.verify(proof, [DOMAIN, body])
    if (node["id"] != sha256(identity.canonical([DOMAIN, body, proof])).hexdigest()
            or not isinstance(node["subtitles"], str) or not isinstance(node["report"], str)
            or digest(node["subtitles"]) != body["subtitle_sha256"] or digest(node["report"]) != body["report_sha256"]):
        raise ValueError("The approval or its evidence does not match the recorded checksum.")
    report = json.loads(node["report"], object_pairs_hook=identity.unique_fields)
    if (not isinstance(report, dict) or report.get("export_sha256") != body["subtitle_sha256"]
            or report.get("project_revision") != body["revision"] or report.get("project_id") != body["project_id"]
            or report.get("format") != body["format"] or report.get("approval_media_sha256") != body["media_sha256"]
            or report.get("unreviewed_count") != 0):
        raise ValueError("The approval report does not match the reviewed export.")
    return body


def graph(nodes):
    # Archives can carry multiple independently created works for the same media.
    by_id, roots, children = {}, {}, set()
    for node in nodes:
        body = node["body"]
        work, parents = body["work_id"], body["parents"]
        if (node["id"] in by_id or parents != sorted(set(parents))
                or any(parent not in by_id or by_id[parent]["body"]["work_id"] != work for parent in parents)):
            raise ValueError("The approval history contains a duplicate, missing parent or invalid link.")
        if not parents:
            if work in roots or body["action"] != "approved":
                raise ValueError("A work must have a single approved starting revision.")
            roots[work] = node["signature"]["fingerprint"]
        if body["action"] == "official" and node["signature"]["fingerprint"] != roots[work]:
            raise ValueError("Only the work's original approving key can designate an official revision.")
        by_id[node["id"]] = node
        children.update(parents)
    return [node for node in nodes if node["id"] not in children], roots


def read(db, media_sha256: str, parent_ids=()) -> list:
    placeholders = ",".join("?" for _ in parent_ids)
    additional = f" OR id IN ({placeholders})" if parent_ids else ""
    rows = db.execute(f"""SELECT document FROM studio_approvals
        WHERE work IN (SELECT work FROM studio_approvals WHERE digest=?{additional}) ORDER BY rowid""",
        (media_sha256, *parent_ids))
    return [json.loads(row["document"]) for row in rows]


def merge(db, media_sha256: str, incoming: list):
    if not incoming:
        return
    current = read(db, media_sha256, tuple(node["id"] for node in incoming))
    known = {node["id"] for node in current}
    new = [node for node in incoming if node["id"] not in known]
    if not new:
        return
    size_limit(current + new)
    graph(current + new)
    store(db, new)


def store(db, nodes):
    db.executemany("INSERT INTO studio_approvals VALUES (?, ?, ?, ?)", (
        (node["body"]["media_sha256"], node["id"], node["body"]["work_id"], identity.canonical(node).decode("utf-8")) for node in nodes
    ))


def overview(nodes) -> list:
    heads, roots = graph(nodes)
    head_ids = {node["id"] for node in heads}
    return [
        {"id": node["id"], **node["body"], "fingerprint": node["signature"]["fingerprint"],
         "head": node["id"] in head_ids, "owner_key": roots[node["body"]["work_id"]]}
        for node in nodes
    ]
