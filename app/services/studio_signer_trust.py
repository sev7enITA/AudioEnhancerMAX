"""Local trust decisions for Studio register signing keys."""
import re
from uuid import uuid4


class SignerConflict(ValueError):
    """A trust decision conflicts with the expected signer or current roster."""


def roster(db):
    return [dict(row) for row in db.execute("""
        SELECT s.id, s.name, k.fingerprint, k.confirmed_at
        FROM trusted_studio_signers s JOIN studio_signer_keys k ON k.signer_id=s.id
        WHERE k.active=1 ORDER BY s.name_key
    """)]


def confirm(db, name, fingerprint, stamp):
    name = name.strip()
    fingerprint = normalize_fingerprint(fingerprint)
    if not name or any(ord(char) < 32 for char in name):
        raise ValueError("Enter a name for the signer.")
    if db.execute("SELECT 1 FROM trusted_studio_signers WHERE name_key=?", (name.casefold(),)).fetchone():
        raise SignerConflict("This signer already exists. Use Replace key to change its fingerprint.")
    if db.execute("SELECT 1 FROM studio_signer_keys WHERE fingerprint=?", (fingerprint,)).fetchone():
        raise SignerConflict("This fingerprint is already recorded in the local signer list.")
    signer_id = uuid4().hex
    db.execute("INSERT INTO trusted_studio_signers VALUES (?, ?, ?)", (signer_id, name, name.casefold()))
    db.execute("INSERT INTO studio_signer_keys VALUES (?, ?, ?, 1)", (fingerprint, signer_id, stamp))


def normalize_fingerprint(fingerprint):
    fingerprint = fingerprint.strip().lower()
    if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise ValueError("Enter a 64-digit SHA-256 signing key fingerprint.")
    return fingerprint


def replace(db, signer_id, previous, fingerprint, stamp):
    previous, fingerprint = map(normalize_fingerprint, (previous, fingerprint))
    active = db.execute("SELECT fingerprint FROM studio_signer_keys WHERE signer_id=? AND active=1",
                        (signer_id,)).fetchone()
    if not active or active["fingerprint"] != previous:
        raise SignerConflict("The expected signer changed locally. Reload the signer list.")
    if previous == fingerprint:
        return
    existing = db.execute("SELECT signer_id FROM studio_signer_keys WHERE fingerprint=?", (fingerprint,)).fetchone()
    if existing and existing["signer_id"] != signer_id:
        raise SignerConflict("This key belongs to another signer in the local list.")
    db.execute("UPDATE studio_signer_keys SET active=0 WHERE fingerprint=?", (previous,))
    db.execute("""INSERT INTO studio_signer_keys VALUES (?, ?, ?, 1)
                  ON CONFLICT(fingerprint) DO UPDATE SET active=1, confirmed_at=excluded.confirmed_at""",
               (fingerprint, signer_id, stamp))


def remove(db, signer_id, fingerprint):
    result = db.execute("""DELETE FROM trusted_studio_signers WHERE id=? AND EXISTS (
        SELECT 1 FROM studio_signer_keys WHERE signer_id=? AND fingerprint=? AND active=1)
    """, (signer_id, signer_id, normalize_fingerprint(fingerprint)))
    if not result.rowcount:
        raise SignerConflict("The signer changed locally. Reload the signer list.")


def lookup(db, fingerprints):
    keys = db.execute("""SELECT k.fingerprint, k.active, s.name FROM studio_signer_keys k
                         JOIN trusted_studio_signers s ON s.id=k.signer_id""")
    return {row["fingerprint"]: {"status": "trusted" if row["active"] else "retired", "name": row["name"]}
            for row in keys if row["fingerprint"] in fingerprints}


def assess_import(db, digest, fingerprint, expected_signer):
    if expected_signer:
        expected = db.execute("""SELECT k.fingerprint, s.name FROM studio_signer_keys k
            JOIN trusted_studio_signers s ON s.id=k.signer_id WHERE s.id=? AND k.active=1""", (expected_signer,)).fetchone()
        if not expected:
            raise SignerConflict("The expected signer is no longer in the local list. Reload the signer list.")
        if expected["fingerprint"] != fingerprint:
            raise SignerConflict(f"Signing key changed for {expected['name']}. Expected {expected['fingerprint']}, received {fingerprint}.")
    result = lookup(db, {fingerprint}).get(fingerprint, {"status": "unknown"})
    if result["status"] == "unknown":
        prior = db.execute("""SELECT DISTINCT s.name, s.name_key FROM file_events e
            JOIN local_file_events l ON l.digest=e.digest AND l.id=e.id
            JOIN studio_signer_keys k ON json_extract(e.document, '$.target')='key:' || k.fingerprint
            JOIN trusted_studio_signers s ON s.id=k.signer_id
            WHERE e.digest=? AND k.active=1 AND json_extract(e.document, '$.action')
                IN ('Imported file identity', 'Merged shared file history') ORDER BY s.name_key""", (digest,))
        result["previous_trusted_signers"] = [row["name"] for row in prior]
    return result


def has_receipt(db, digest, fingerprint):
    return db.execute("""SELECT 1 FROM file_events e JOIN local_file_events l ON l.digest=e.digest AND l.id=e.id
        WHERE e.digest=? AND json_extract(e.document, '$.target')=? AND json_extract(e.document, '$.action')
             IN ('Imported file identity', 'Merged shared file history') LIMIT 1
    """, (digest, f"key:{fingerprint}")).fetchone() is not None
