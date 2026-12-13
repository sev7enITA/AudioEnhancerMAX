"""Authenticated pilot transport for Studio approval deltas."""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from secrets import token_hex
import ssl
from urllib.parse import urlsplit

from app.services import project_studio as studio, studio_approvals as approvals
from app.services import studio_file_identity as identity, studio_signer_trust as trust
from app.services.artifact_store import sha256_file

DOMAIN = "audioenhancermax.studio-pod-batch/v1"
PAGE_SIZE = 24
PAGE_BYTES = approvals.MAX_EVIDENCE_BYTES
WIRE_BYTES = PAGE_BYTES + 4096
PATH = re.compile(r"/v1/work/([a-f0-9]{32})/(-|[a-f0-9]{64})/([a-f0-9]{32})")


@dataclass(frozen=True)
class WorkPolicy:
    work: str
    root: str
    authors: frozenset[str]

    def __post_init__(self):
        if (not re.fullmatch(r"[a-f0-9]{32}", self.work) or not re.fullmatch(r"[a-f0-9]{64}", self.root)
                or not self.authors or any(not re.fullmatch(r"[a-f0-9]{64}", author) for author in self.authors)):
            raise ValueError("Set the work ID, root approval ID and permitted author fingerprints.")


def make_page(work, after, nonce, key):
    with studio.DB_LOCK, closing(studio.connect()) as db:
        start = 0
        if after != "-":
            previous = db.execute("SELECT rowid FROM studio_approvals WHERE work=? AND id=?", (work, after)).fetchone()
            if not previous:
                raise ValueError("The source no longer has the requested cursor.")
            start = previous["rowid"]
        rows = db.execute("SELECT document FROM studio_approvals WHERE work=? AND rowid>? ORDER BY rowid LIMIT ?",
                          (work, start, PAGE_SIZE + 1)).fetchall()
    nodes = []
    size = 2
    for row in rows[:PAGE_SIZE]:
        document = row["document"]
        size += len(document.encode("utf-8")) + bool(nodes)
        if size > PAGE_BYTES:
            if not nodes:
                raise ValueError("A single approval exceeds the transfer limit.")
            break
        nodes.append(json.loads(document))
    body = {"work": work, "after": after, "nonce": nonce, "nodes": nodes, "more": len(rows) > len(nodes)}
    return {"body": body, "signature": identity.sign(key, [DOMAIN, body])}


def cursor(db, signer_id, work):
    row = db.execute("SELECT approval_id FROM studio_sync_cursors WHERE signer_id=? AND work=?",
                     (signer_id, work)).fetchone()
    return row["approval_id"] if row else "-"


def verify_local_media(db, digests):
    for digest in digests:
        rows = db.execute("SELECT project, document FROM assets WHERE json_extract(document, '$.sha256')=?", (digest,))
        for row in rows:
            item = json.loads(row["document"])
            media, _pcm = studio.media_paths(row["project"], item)
            if media.is_file() and sha256_file(media) == digest:
                break
        else:
            raise studio.MissingStudioMedia(f"Provision the exact source media before syncing: SHA-256 {digest}.")


def accept_page(packet, policy, expected_signer, after, nonce):
    if not isinstance(packet, dict) or set(packet) != {"body", "signature"} or not isinstance(packet["body"], dict):
        raise ValueError("Invalid approval batch.")
    body = packet["body"]
    if (set(body) != {"work", "after", "nonce", "nodes", "more"} or body["work"] != policy.work
            or body["after"] != after or body["nonce"] != nonce or type(body["more"]) is not bool):
        raise ValueError("The signed batch does not match the requested work, cursor or nonce.")
    fingerprint = identity.verify(packet["signature"], [DOMAIN, body])
    nodes = body["nodes"]
    if (not isinstance(nodes, list) or len(nodes) > PAGE_SIZE or len(identity.canonical(nodes)) > PAGE_BYTES
            or (body["more"] and not nodes)):
        raise ValueError("Invalid approval page size.")
    seen = set()
    for node in nodes:
        approval = approvals.verify_node(node)
        if (approval["work_id"] != policy.work or node["signature"]["fingerprint"] not in policy.authors
                or node["id"] in seen or node["id"] == after):
            raise ValueError("The batch contains an unexpected approval or author.")
        seen.add(node["id"])
    if not expected_signer:
        raise ValueError("Configure the expected active signer before syncing.")
    with studio.DB_LOCK, closing(studio.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        trust.assess_import(db, None, fingerprint, expected_signer)
        if cursor(db, expected_signer, policy.work) != after:
            raise studio.StaleStudioProject("The sync cursor advanced. Fetch again before importing.")
        rows = db.execute("SELECT document FROM studio_approvals WHERE work=? ORDER BY rowid", (policy.work,))
        current = [json.loads(row["document"]) for row in rows]
        known = {node["id"] for node in current}
        new = [node for node in nodes if node["id"] not in known]
        combined = current + new
        if not combined or combined[0]["id"] != policy.root:
            raise ValueError("The work's starting approval differs from the configured root.")
        approvals.graph(combined)
        verify_local_media(db, {node["body"]["media_sha256"] for node in new})
        approvals.store(db, new)
        latest = nodes[-1]["id"] if nodes else after
        db.execute("INSERT OR REPLACE INTO studio_sync_cursors VALUES (?, ?, ?)", (expected_signer, policy.work, latest))
    return {"received": len(nodes), "inserted": len(new), "cursor": latest, "more": body["more"]}


def tls_context(ca, certificate, private_key, *, server=False):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_verify_locations(cafile=str(ca))
    context.load_cert_chain(str(certificate), str(private_key))
    context.verify_mode = ssl.CERT_REQUIRED
    return context


def pod_server(bind, port, context, peers, signing_directory):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            match = PATH.fullmatch(self.path)
            if not match:
                self.send_error(404)
                return
            work, after, nonce = match.groups()
            fingerprint = sha256(self.connection.getpeercert(binary_form=True)).hexdigest()
            if work not in peers.get(fingerprint, ()):
                self.send_error(403)
                return
            try:
                key = identity.signing_key(signing_directory)
                page = make_page(work, after, nonce, key)
            except ValueError:
                self.send_error(409, "Cannot continue from the supplied cursor")
                return
            except OSError:
                self.send_error(503, "Signing store unavailable")
                return
            payload = identity.canonical(page)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    class Server(ThreadingHTTPServer):
        def process_request_thread(self, request, address):
            request.settimeout(10)
            try:
                secure = context.wrap_socket(request, server_side=True)
            except OSError:
                self.shutdown_request(request)
                return
            super().process_request_thread(secure, address)

    return Server((bind, port), Handler)


def download_page(origin, context, server_fingerprint, path):
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username or url.password or url.path not in {"", "/"}
            or url.query or url.fragment):
        raise ValueError("Configure an HTTPS origin for the remote pod.")
    with closing(HTTPSConnection(url.hostname, url.port or 443, context=context, timeout=10)) as connection:
        connection.connect()
        if sha256(connection.sock.getpeercert(binary_form=True)).hexdigest() != server_fingerprint:
            raise ValueError("The remote TLS certificate differs from the configured fingerprint.")
        connection.request("GET", path)
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError(f"Remote pod returned HTTP {response.status}.")
            data = response.read(WIRE_BYTES + 1)
    if len(data) > WIRE_BYTES:
        raise ValueError("The remote batch exceeds the wire limit.")
    return json.loads(data, object_pairs_hook=identity.unique_fields)


def sync(origin, context, server_fingerprint, policy, expected_signer, *, max_pages=100):
    if not expected_signer or max_pages < 1:
        raise ValueError("Sync requires an active signer ID and a positive page limit.")
    stats = {"pages": 0, "received": 0, "inserted": 0}
    for _ in range(max_pages):
        with studio.DB_LOCK, closing(studio.connect()) as db:
            after = cursor(db, expected_signer, policy.work)
        nonce = token_hex(16)
        packet = download_page(origin, context, server_fingerprint, f"/v1/work/{policy.work}/{after}/{nonce}")
        page = accept_page(packet, policy, expected_signer, after, nonce)
        stats["pages"] += 1
        stats["received"] += page["received"]
        stats["inserted"] += page["inserted"]
        if not page["more"]:
            break
    return {**stats, "cursor": page["cursor"], "more": page["more"]}
