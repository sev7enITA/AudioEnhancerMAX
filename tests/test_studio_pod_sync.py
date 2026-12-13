"""Exercise the incremental pilot over actual mutual TLS connections."""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import ipaddress
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import pytest

from app.services import project_studio as studio, studio_approvals as approvals, studio_file_identity as identity
from app.services import studio_pod_sync as pods, studio_signer_trust as trust
from test_project_studio import source_bytes


def issue_credentials(folder):
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Studio pod test CA')])

    def issue(name, subject_key, ca=False):
        subject = issuer if ca else x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(subject_key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
                   .not_valid_after(now + timedelta(days=1)).add_extension(x509.BasicConstraints(ca=ca, path_length=None), True))
        if not ca:
            builder = (builder.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
                       .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]), False))
        return builder.sign(ca_key, hashes.SHA256())

    ca = folder / 'ca.pem'
    ca.write_bytes(issue('CA', ca_key, ca=True).public_bytes(serialization.Encoding.PEM))
    result = []
    for name in ('a', 'b', 'unlisted'):
        key = ec.generate_private_key(ec.SECP256R1())
        cert = issue(name, key)
        private, certificate = folder / f'{name}.key', folder / f'{name}.pem'
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        private.chmod(0o600)
        certificate.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        result.append(({'ca': str(ca), 'certificate': str(certificate), 'private_key': str(private)}, cert.fingerprint(hashes.SHA256()).hex()))
    return result


def free_port():
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1', 0))
        return reserve.getsockname()[1]


@contextmanager
def start_pod(data, config, log_path):
    repository = Path(__file__).resolve().parents[1]
    path = log_path.with_suffix('.json')
    path.write_text(json.dumps(config))
    env = {**os.environ, 'PYTHONPATH': str(repository), 'AEMAX_DATA_DIR': str(data)}
    with log_path.open('w+') as log:
        process = subprocess.Popen([sys.executable, 'scripts/studio_pod.py', 'serve', str(path)], cwd=repository,
                                   env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                if 'Listening on' in log_path.read_text():
                    break
                if process.poll() is not None:
                    pytest.fail(log_path.read_text())
                time.sleep(.025)
            else:
                pytest.fail('Pod failed readiness: ' + log_path.read_text())
            yield f"https://127.0.0.1:{config['port']}"
        finally:
            process.terminate()
            process.wait(timeout=10)


def test_pod_mtls_incremental_resume_and_active_signer_rotation(tmp_path, monkeypatch):
    (tls_a, cert_a), (tls_b, cert_b), (tls_extra, _cert_extra) = issue_credentials(tmp_path)
    client_a, client_b, unlisted = (pods.tls_context(**parameters) for parameters in (tls_a, tls_b, tls_extra))
    unauthenticated = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    unauthenticated.load_verify_locations(cafile=tls_b['ca'])
    folder_a, folder_b = tmp_path / 'studio-a', tmp_path / 'studio-b'
    relay_a, relay_b, rotated_a = (tmp_path / label for label in ('relay-a', 'relay-b', 'relay-a-new'))
    keys = [identity.signing_key(path) for path in (relay_a, relay_b, rotated_a)]
    sender_a, sender_b, sender_new = map(identity.key_fingerprint, keys)
    work = uuid4().hex
    original = source_bytes()
    media = sha256(original).hexdigest()
    monkeypatch.setattr(studio, 'DATA_DIR', folder_a)
    project_a = studio.create_project('Pod A')['id']
    asset_a = studio.import_asset(project_a, 'synthetic.wav', io.BytesIO(original))
    author_a = identity.signing_key(studio.studio_root() / 'identity-signing')
    roster_a = studio.update_trusted_signers(trust.confirm, 'Pod B', sender_b, studio.now())[0]
    monkeypatch.setattr(studio, 'DATA_DIR', folder_b)
    project_b = studio.create_project('Pod B')['id']
    asset_b = studio.import_asset(project_b, 'synthetic.wav', io.BytesIO(original))
    author_b = identity.signing_key(studio.studio_root() / 'identity-signing')
    roster_b = studio.update_trusted_signers(trust.confirm, 'Pod A', sender_a, studio.now())[0]

    def make(key, project, revision, parents):
        output = f'WEBVTT\n\n00:00:00.100 --> 00:00:00.600\nTest revision {revision}\n'
        report = json.dumps({'project_id': project, 'project_revision': revision, 'export_sha256': approvals.digest(output),
                             'format': 'vtt', 'approval_media_sha256': media, 'unreviewed_count': 0})
        return approvals.make(key, {'work_id': work, 'parents': sorted(parents), 'media_sha256': media,
                                    'project_id': project, 'revision': revision, 'format': 'vtt',
                                    'action': 'approved', 'time': studio.now()}, output, report)

    chain = []
    for revision in range(1, 150):
        chain.append(make(author_a, project_a, revision, [chain[-1]['id']] if chain else []))
    policy = pods.WorkPolicy(work, chain[0]['id'], frozenset(map(identity.key_fingerprint, (author_a, author_b))))
    monkeypatch.setattr(studio, 'DATA_DIR', folder_a)
    with closing(studio.connect()) as db, db:
        approvals.store(db, chain)
    monkeypatch.setattr(studio, 'DATA_DIR', folder_b)
    config_a = {'tls': tls_a, 'port': free_port(), 'peers': {cert_b: [work]}, 'signing_directory': str(relay_a)}
    config_b = {'tls': tls_b, 'port': free_port(), 'peers': {cert_a: [work]}, 'signing_directory': str(relay_b)}
    path = f'/v1/work/{work}/-/{"a" * 32}'
    with start_pod(folder_a, config_a, tmp_path / 'first.log') as remote:
        with pytest.raises(OSError):
            pods.download_page(remote, unauthenticated, cert_a, path)
        with pytest.raises(ValueError, match='HTTP 403'):
            pods.download_page(remote, unlisted, cert_a, path)
        with pytest.raises(ValueError, match='HTTP 403'):
            pods.download_page(remote, client_b, cert_a, f'/v1/work/{uuid4().hex}/-/{"a" * 32}')
        with pytest.raises(ValueError, match='certificate differs'):
            pods.download_page(remote, client_b, '0' * 64, path)
        packet = pods.download_page(remote, client_b, cert_a, path)
        with pytest.raises(ValueError, match='requested work, cursor or nonce'):
            pods.accept_page(packet, policy, roster_b['id'], '-', 'b' * 32)
        disallowed = pods.WorkPolicy(work, policy.root, frozenset({identity.key_fingerprint(author_b)}))
        with pytest.raises(ValueError, match='unexpected approval or author'):
            pods.sync(remote, client_b, cert_a, disallowed, roster_b['id'])
        media_path, _ = studio.media_paths(project_b, asset_b)
        missing = media_path.with_suffix('.renamed')
        media_path.rename(missing)
        try:
            with pytest.raises(studio.MissingStudioMedia):
                pods.sync(remote, client_b, cert_a, policy, roster_b['id'])
            with closing(studio.connect()) as db:
                assert pods.cursor(db, roster_b['id'], work) == '-'
                assert not approvals.read(db, media)
        finally:
            missing.rename(media_path)
        pull = tmp_path / 'pull.json'
        pull.write_text(json.dumps({'tls': tls_b, 'origin': remote, 'server_certificate_sha256': cert_a,
                                    'work': policy.work, 'root': policy.root, 'authors': sorted(policy.authors),
                                    'expected_signer': roster_b['id'], 'max_pages': 2}))
        repository = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, 'scripts/studio_pod.py', 'pull', str(pull)], cwd=repository,
                             env={**os.environ, 'PYTHONPATH': str(repository), 'AEMAX_DATA_DIR': str(folder_b)},
                             check=True, capture_output=True, text=True, timeout=20)
        partial = json.loads(run.stdout)
        assert partial == {'pages': 2, 'received': 48, 'inserted': 48, 'cursor': chain[47]['id'], 'more': True}
    with pytest.raises(OSError):
        pods.sync(remote, client_b, cert_a, policy, roster_b['id'])

    studio.update_trusted_signers(trust.replace, roster_b['id'], sender_a, sender_new, studio.now())
    with start_pod(folder_a, config_a, tmp_path / 'retired.log') as remote:
        with pytest.raises(trust.SignerConflict, match='Signing key changed'):
            pods.sync(remote, client_b, cert_a, policy, roster_b['id'])
    with closing(studio.connect()) as db:
        assert pods.cursor(db, roster_b['id'], work) == chain[47]['id']
        assert len(approvals.read(db, media)) == 48

    config_a['signing_directory'] = str(rotated_a)
    with start_pod(folder_a, config_a, tmp_path / 'rotated.log') as remote:
        complete = pods.sync(remote, client_b, cert_a, policy, roster_b['id'])
        assert complete == {'pages': 5, 'received': 101, 'inserted': 101, 'cursor': chain[-1]['id'], 'more': False}
        assert pods.sync(remote, client_b, cert_a, policy, roster_b['id'])['inserted'] == 0
        with pytest.raises(ValueError, match='portable revision history limit'):
            studio.export_file_identity(project_b, asset_b['id'], tmp_path / 'large.zip')
        peer = make(author_b, project_b, 1, [chain[-2]['id']])
        with closing(studio.connect()) as db, db:
            approvals.store(db, [peer])

        with start_pod(folder_b, config_b, tmp_path / 'peer.log') as peer_remote:
            monkeypatch.setattr(studio, 'DATA_DIR', folder_a)
            reverse = pods.sync(peer_remote, client_a, cert_b, policy, roster_a['id'])
            assert reverse['received'] == 150 and reverse['inserted'] == 1
            with closing(studio.connect()) as db:
                heads, _ = approvals.graph(approvals.read(db, media))
                assert {node['id'] for node in heads} == {chain[-1]['id'], peer['id']}
            revision = studio.get_project(project_a)
            document = {key: revision[key] for key in studio.StudioDocument.model_fields}
            document['clips'] = [{'id': 'pilot', 'track_id': 'track-1', 'asset_id': asset_a['id'], 'out_point': .8}]
            document['captions'] = [{'id': 'pilot', 'asset_id': asset_a['id'], 'start': .1, 'end': .6,
                                     'text': 'Reviewed official revision', 'reviewed': True}]
            saved = studio.save_project(project_a, revision['revision'], studio.StudioDocument.model_validate(document), 'Pilot review')
            identity_view = studio.approve_revision(project_a, asset_a['id'], saved['revision'], 'vtt',
                                                    [peer['id'], chain[-1]['id']], True)
            official, = [node for node in identity_view['approvals'] if node['head']]
            assert official['action'] == 'official'
            monkeypatch.setattr(studio, 'DATA_DIR', folder_b)
            assert pods.sync(remote, client_b, cert_a, policy, roster_b['id'])['inserted'] == 1
            with closing(studio.connect()) as db:
                items = approvals.read(db, media)
                assert len(items) == 151
                heads, _ = approvals.graph(items)
                assert [node['id'] for node in heads] == [official['id']]
    print('mTLS: absent/unlisted certificate and wrong pin rejected; 48 committed before interruption; '
          'retired relay key rejected; 101 resumed; both directions converged at 151 approvals with one official head.')
