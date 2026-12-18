"""Generate disposable public-only enrollment vectors and test local decisions."""
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import pytest

from app.services import c2pa_enrollment_check as enrollment

PEM = serialization.Encoding.PEM


def vectors(now):
    root_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic enrollment fixture")])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic certificate authority")])
    days = timedelta(days=1)
    request = x509.CertificateSigningRequestBuilder().subject_name(subject).sign(leaf_key, hashes.SHA256())

    def cert(name, parent, key, signer, *, ca=False, cert_sign=False, digital=True, purpose=None,
             starts=now-days, ends=now+days):
        builder = (x509.CertificateBuilder().subject_name(name).issuer_name(parent).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(starts).not_valid_after(ends)
                   .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
                   .add_extension(x509.KeyUsage(digital, False, False, False, False, cert_sign, cert_sign, False, False),
                                  critical=True))
        if purpose:
            builder = builder.add_extension(x509.ExtendedKeyUsage([purpose]), critical=False)
        return builder.sign(signer, hashes.SHA256())

    authority = cert(issuer, issuer, root_key, root_key, ca=True, cert_sign=True)
    no_ca = cert(issuer, issuer, root_key, root_key, ca=False)
    pin = authority.fingerprint(hashes.SHA256()).hex()

    def leaf(*, key=leaf_key, signer=root_key, purpose=enrollment.CLAIM_SIGNING, **kwargs):
        return cert(subject, issuer, key, signer, purpose=purpose, **kwargs)

    legit = leaf()
    alt_key = ec.generate_private_key(ec.SECP256R1())

    def pair(cert, authority=authority):
        return cert.public_bytes(PEM) + authority.public_bytes(PEM)

    return request.public_bytes(PEM), pin, {
        "pinned": (pair(legit), pin, None),
        "unconfirmed": (pair(legit), None, None),
        "wrong-pin": (pair(legit), "0" * 64, "expected-anchor-fingerprint"),
        "wrong-csr-key": (pair(leaf(key=alt_key)), pin, "leaf-matches-request-key"),
        "wrong-signature": (pair(leaf(signer=alt_key)), pin, "ordered-certificate-signatures"),
        "expired": (pair(leaf(starts=now-2*days, ends=now-days)), pin, "all-certificates-in-date"),
        "not-yet-valid": (pair(leaf(starts=now+days, ends=now+2*days)), pin, "all-certificates-in-date"),
        "wrong-purpose": (pair(leaf(purpose=ExtendedKeyUsageOID.SERVER_AUTH)), pin, "leaf-claim-signing-purpose"),
        "no-digital-signature": (pair(leaf(digital=False)), pin, "leaf-key-usage"),
        "no-ca": (pair(legit,no_ca), None, "issuer-ca-key-usage"),
        "not-p256": (pair(leaf(key=ec.generate_private_key(ec.SECP384R1()))), pin, "leaf-p256-key"),
        "reversed": (pair(authority,legit), pin, "ordered-certificate-signatures"),
    }


def test_enrollment_matrix_preserves_separate_governance_decisions_and_public_bindings():
    now = datetime.now(timezone.utc)
    request, anchor_pin, samples = vectors(now)
    for label, (chain, pin, expected) in samples.items():
        report = enrollment.inspect_enrollment(request, chain, pin, now)
        assert report["result"] == ("blocked" if expected else "local-checks-passed"), label
        if expected:
            assert {"check": expected, "result": "fail"} in report["checks"], label
        assert report["clock_basis"] == "local-system-clock"
        assert report["revocation"] == report["timestamp"] == "not-checked"
        assert report["organization_review"] == "pending-human-review"
    pinned = enrollment.inspect_enrollment(request, samples["pinned"][0], anchor_pin, now)
    assert pinned["terminal_pin"] == "matches" and pinned["subject_matches_request"]
    assert enrollment.inspect_enrollment(request, samples["pinned"][0], None, now)["terminal_pin"] == "unconfirmed"


def test_repeated_certificates_empty_and_large_inputs_are_rejected():
    now = datetime.now(timezone.utc)
    request, pin, samples = vectors(now)
    chain = samples["pinned"][0]
    for malformed in (b"", chain * 2, b"x" * (enrollment.MAX_INPUT_BYTES + 1)):
        with pytest.raises(ValueError):
            enrollment.inspect_enrollment(request, malformed, pin, now)
