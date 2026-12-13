"""Content-addressed, portable Studio activity records."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import zipfile

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field

from app.services import content_credentials

INDEX = "File Identity.json"
LIMIT = 16 * 1024 * 1024
SCHEMA = "audioenhancermax.file-identity/v2"
REGISTER_DOMAIN = "audioenhancermax.file-identity.register/v2"
EVENT_DOMAIN = "audioenhancermax.file-identity.event/v2"


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)
    time: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
    action: str = Field(min_length=1, max_length=100)
    target: str = Field(pattern=r"^[\w.:-]{1,128}$")


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def event_id(digest: str, event: dict) -> str:
    return sha256(canonical([digest, event])).hexdigest()


def signing_key(directory: Path) -> Ed25519PrivateKey:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():
        raise OSError("The Studio signing directory is not a private local directory.")
    path = directory / "ed25519.key"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        temporary = None
        try:
            with NamedTemporaryFile(dir=directory, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(Ed25519PrivateKey.generate().private_bytes_raw())
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
        descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        details = os.fstat(stream.fileno())
        if (not stat.S_ISREG(details.st_mode) or details.st_size != 32
                or (os.name == "posix" and (details.st_mode & 0o077 or details.st_uid != os.getuid()))):
            raise OSError("The Studio signing key requires an owner-only file.")
        return Ed25519PrivateKey.from_private_bytes(stream.read(32))


def key_fingerprint(key: Ed25519PrivateKey) -> str:
    return sha256(key.public_key().public_bytes_raw()).hexdigest()


def sign(key: Ed25519PrivateKey, payload: list) -> dict:
    return {
        "algorithm": "Ed25519", "public_key": key.public_key().public_bytes_raw().hex(),
        "fingerprint": key_fingerprint(key), "value": key.sign(canonical(payload)).hex(),
    }


def verify(proof: dict, payload: list) -> str:
    if (not isinstance(proof, dict) or set(proof) != {"algorithm", "public_key", "fingerprint", "value"}
            or proof["algorithm"] != "Ed25519"
            or any(not isinstance(proof[field], str) or not re.fullmatch(pattern, proof[field])
                   for field, pattern in (("public_key", r"[a-f0-9]{64}"), ("fingerprint", r"[a-f0-9]{64}"),
                                          ("value", r"[a-f0-9]{128}")))):
        raise ValueError("The file activity register has an invalid signature format.")
    public_key = bytes.fromhex(proof["public_key"])
    fingerprint = sha256(public_key).hexdigest()
    if fingerprint != proof["fingerprint"]:
        raise ValueError("The signing key does not match its fingerprint.")
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(bytes.fromhex(proof["value"]), canonical(payload))
    except InvalidSignature as exc:
        raise ValueError("The file activity signature could not be verified.") from exc
    return fingerprint


def save_event_signature(db, digest: str, identity: str, proof: dict) -> bool:
    return bool(db.execute("INSERT OR IGNORE INTO file_event_signatures VALUES (?, ?, ?, ?)",
                           (digest, identity, proof["fingerprint"], canonical(proof).decode("utf-8"))).rowcount)


def signed_events(db, digest: str, key: Ed25519PrivateKey, local_ids: set[str]) -> list:
    signatures = {}
    for row in db.execute("SELECT id, document FROM file_event_signatures WHERE digest=? ORDER BY fingerprint", (digest,)):
        signatures.setdefault(row["id"], []).append(json.loads(row["document"]))
    rows = events(db, digest)
    for row in rows:
        identity = row["id"]
        event = {field: value for field, value in row.items() if field != "id"}
        payload = [EVENT_DOMAIN, digest, event]
        proofs = signatures.get(identity, [])
        if not proofs and identity in local_ids:
            proof = sign(key, payload)
            save_event_signature(db, digest, identity, proof)
            proofs = [proof]
        for proof in proofs:
            verify(proof, payload)
        row["signatures"] = proofs
    return rows


def append(db, digest: str, event: dict, *, local: bool = True):
    identity = event_id(digest, event)
    inserted = db.execute("INSERT OR IGNORE INTO file_events VALUES (?, ?, ?)",
                          (digest, identity, canonical(event).decode("utf-8"))).rowcount
    if local:
        db.execute("INSERT OR IGNORE INTO local_file_events VALUES (?, ?)", (digest, identity))
    return bool(inserted)


def events(db, digest: str) -> list:
    rows = db.execute("SELECT id, document FROM file_events WHERE digest=?", (digest,))
    return sorted(({"id": row["id"], **json.loads(row["document"])} for row in rows),
                  key=lambda event: (event["time"], event["project_id"], event["revision"], event["id"]))


def inspect(source, suffix: str) -> dict:
    if suffix not in content_credentials.MEDIA_TYPES:
        return {"status": "unsupported_format"}
    try:
        with source.open("rb") as stream:
            return content_credentials.inspect_stream(stream, suffix)
    except content_credentials.CredentialsUnavailable:
        return {"status": "unavailable"}
    except content_credentials.CredentialsError:
        return {"status": "unreadable"}


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("The register contains a duplicate JSON field.")
        result[key] = value
    return result


def read_package(archive: zipfile.ZipFile, suffixes: set, max_bytes: int, expected_fingerprint: str = ""):
    index = archive.getinfo(INDEX)
    if index.file_size > LIMIT:
        raise ValueError("The file activity register exceeds 16 MB.")
    manifest = json.loads(archive.read(index), object_pairs_hook=unique_fields)
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ValueError("Choose a signed file identity package. Re-export older packages from Studio to sign them.")
    proof = manifest.pop("register_signature", None)
    fingerprint = verify(proof, [REGISTER_DOMAIN, manifest])
    expected = expected_fingerprint.strip().lower()
    if expected and fingerprint != expected:
        raise ValueError("The package signature uses a different signing key than expected.")
    digest, filename = manifest.get("sha256"), manifest.get("filename")
    if (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or manifest.get("identity") != f"sha256:{digest}" or not isinstance(filename, str)
            or not 1 <= len(filename) <= 160 or any(char in filename for char in "/\\\r\n\x00")):
        raise ValueError("The package has an invalid file identity.")
    suffix = "." + filename.rsplit(".", 1)[-1].lower()
    if suffix not in suffixes:
        raise ValueError("The package has an unsupported media type.")
    media = archive.getinfo("Media/" + filename)
    if not 0 < media.file_size <= max_bytes:
        raise ValueError("The package media exceeds the import limit.")
    if sorted(archive.namelist()) != sorted((media.filename, INDEX)):
        raise ValueError("The package contains unexpected or duplicate entries.")
    if not isinstance(manifest.get("events"), list):
        raise ValueError("The package has an invalid activity register.")
    ledger = []
    seen = set()
    for row in manifest["events"]:
        if not isinstance(row, dict):
            raise ValueError("The package contains an invalid activity.")
        event = Event.model_validate({key: value for key, value in row.items() if key not in {"id", "signatures"}}).model_dump()
        identity = event_id(digest, event)
        if row.get("id") != identity or identity in seen:
            raise ValueError("An activity checksum differs from the identity register.")
        seen.add(identity)
        proofs = row.get("signatures")
        if not isinstance(proofs, list):
            raise ValueError("The activity register has invalid event signatures.")
        signers = {verify(proof, [EVENT_DOMAIN, digest, event]) for proof in proofs}
        if len(signers) != len(proofs):
            raise ValueError("The activity register contains duplicate signatures.")
        ledger.append((event, proofs))
    from app.services.studio_approvals import verify_nodes
    approvals = verify_nodes(manifest.get("approvals", []), digest)
    return digest, filename, media, ledger, fingerprint, approvals
