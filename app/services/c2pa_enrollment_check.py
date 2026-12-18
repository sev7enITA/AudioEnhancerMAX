"""Offline inspection of a C2PA certificate response against its public CSR."""
from __future__ import annotations

from datetime import datetime
import hashlib

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

SCHEMA = "audioenhancermax.c2pa-enrollment-check/v1"
CLAIM_SIGNING = x509.ObjectIdentifier("1.3.6.1.4.1.62558.2.1")
MAX_INPUT_BYTES = 128 * 1024
MAX_CERTIFICATES = 8


def _digest(cert):
    return cert.fingerprint(hashes.SHA256()).hex()


def _spki(public_key):
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _flag(cert, extension, key):
    try:
        return bool(getattr(cert.extensions.get_extension_for_class(extension).value, key))
    except x509.ExtensionNotFound:
        return False


def _claim_signing(cert):
    try:
        return CLAIM_SIGNING in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return False


def _issued(cert, issuer):
    try:
        cert.verify_directly_issued_by(issuer)
        return True
    except (InvalidSignature, UnsupportedAlgorithm, TypeError, ValueError):
        return False


def _result(identifier, passed):
    return {"check": identifier, "result": "pass" if passed else "fail"}


def inspect_enrollment(request_bytes: bytes, chain_bytes: bytes, expected_anchor: str | None,
                       instant: datetime) -> dict:
    if not (0 < len(request_bytes) <= MAX_INPUT_BYTES and 0 < len(chain_bytes) <= MAX_INPUT_BYTES):
        raise ValueError("Choose a public request and certificate chain up to 128 KiB each.")
    if instant.tzinfo is None:
        raise ValueError("The evaluation instant must include its time zone.")
    request = x509.load_pem_x509_csr(request_bytes)
    chain = x509.load_pem_x509_certificates(chain_bytes)
    if not 2 <= len(chain) <= MAX_CERTIFICATES:
        raise ValueError("Provide the leaf followed by its issuing chain, with two to eight certificates.")
    digests = [_digest(cert) for cert in chain]
    if len(set(digests)) != len(digests):
        raise ValueError("The supplied certificate chain repeats a certificate.")
    leaf, anchor = chain[0], chain[-1]
    public_key = leaf.public_key()
    public_bytes = _spki(public_key)
    terminal_self_issued = anchor.subject == anchor.issuer
    checks = [
        _result("request-signature", request.is_signature_valid),
        _result("leaf-matches-request-key", public_bytes == _spki(request.public_key())),
        _result("leaf-p256-key", isinstance(public_key, ec.EllipticCurvePublicKey)
                and isinstance(public_key.curve, ec.SECP256R1)),
        _result("leaf-claim-signing-purpose", _claim_signing(leaf)),
        _result("leaf-key-usage", _flag(leaf, x509.KeyUsage, "digital_signature")
                and not _flag(leaf, x509.BasicConstraints, "ca")
                and not _flag(leaf, x509.KeyUsage, "key_cert_sign")),
        _result("all-certificates-in-date", all(
            cert.not_valid_before_utc <= instant <= cert.not_valid_after_utc for cert in chain
        )),
        _result("issuer-ca-key-usage", all(
            _flag(cert, x509.BasicConstraints, "ca") and _flag(cert, x509.KeyUsage, "key_cert_sign")
            for cert in chain[1:]
        )),
        _result("ordered-certificate-signatures", all(
            _issued(cert, issuer) for cert, issuer in zip(chain, chain[1:])
        )),
    ]
    if terminal_self_issued:
        checks.append(_result("terminal-self-signature", _issued(anchor, anchor)))
    if expected_anchor:
        checks.append(_result("expected-anchor-fingerprint", expected_anchor == digests[-1]))
    blocked = any(item["result"] == "fail" for item in checks)
    return {
        "schema": SCHEMA, "result": "blocked" if blocked else "local-checks-passed",
        "evaluated_at": instant.isoformat(), "clock_basis": "local-system-clock",
        "request_sha256": hashlib.sha256(request_bytes).hexdigest(),
        "chain_sha256": hashlib.sha256(chain_bytes).hexdigest(),
        "leaf_certificate_sha256": digests[0],
        "leaf_public_key_sha256": hashlib.sha256(public_bytes).hexdigest(),
        "terminal_certificate_sha256": digests[-1],
        "terminal_pin": "unconfirmed" if not expected_anchor else (
            "matches" if expected_anchor == digests[-1] else "mismatch"
        ),
        "subject_matches_request": request.subject == leaf.subject,
        "certificate_count": len(chain),
        "revocation": "not-checked",
        "timestamp": "not-checked",
        "organization_review": "pending-human-review",
        "checks": checks,
    }
