# Studio pod pilot

The pilot exchanges signed Studio approvals and their exact subtitle and report evidence over a dedicated HTTPS endpoint. Studio's local API stays on loopback. The server requires TLS 1.3, verifies the client certificate against the configured CA, and permits each certificate fingerprint to read only its configured works. The client verifies the CA, server hostname and configured server certificate fingerprint.

## Prepare each pod

1. Set `AEMAX_DATA_DIR` to the Studio data directory for that pod and run the commands below from the repository root with the project's Python environment. Use a separate data directory for each pod.
2. Provision each work's original audio in both Studio installations and compare its SHA-256. A batch that refers to a different source can be imported once that exact media is available locally. Sync exchanges approvals and evidence. Media transfer uses the existing Studio import flow.
3. Provision a private CA or an organizational CA trusted for the pilot, a certificate and a private key per pod. Include the HTTPS server name in the server certificate. Use SHA-256 fingerprints of the TLS certificates in DER encoding for the transport policy.
4. Exchange the work ID, the first signed approval ID and the author signing fingerprints through an agreed channel. Exchange each pod's separate Ed25519 relay fingerprint. Confirm the relay in Studio under **Assets → Trusted signers**, then obtain its roster ID from `/api/studio/trusted-signers` on that pod's local Studio. Both pods need the other's relay entry for two-way synchronization.

The relay key defaults to `studio/pod-signing` under `AEMAX_DATA_DIR`. The `fingerprint` command creates the relay key if needed and prints its public fingerprint. An explicit `signing_directory` can select a staged key for a rotation.

## Serve and pull

A server config has this shape. Replace the example paths and identifiers with the pilot values.

```json
{
  "bind": "0.0.0.0",
  "port": 8443,
  "tls": {
    "ca": "/path/to/pilot-ca.pem",
    "certificate": "/path/to/this-pod.pem",
    "private_key": "/path/to/this-pod.key"
  },
  "peers": {
    "SHA256_OF_CLIENT_TLS_CERTIFICATE": ["WORK_ID"]
  }
}
```

A pull config uses the same `tls` structure with the pulling pod's local certificate and key. Configure it for each remote work.

```json
{
  "origin": "https://peer.example.test:8443",
  "server_certificate_sha256": "SHA256_OF_REMOTE_TLS_CERTIFICATE",
  "expected_signer": "LOCAL_ROSTER_ID_FOR_REMOTE_RELAY",
  "work": "WORK_ID",
  "root": "FIRST_APPROVAL_ID",
  "authors": ["APPROVAL_AUTHOR_FINGERPRINT_A", "APPROVAL_AUTHOR_FINGERPRINT_B"],
  "max_pages": 100,
  "interval_seconds": 10,
  "tls": {
    "ca": "/path/to/pilot-ca.pem",
    "certificate": "/path/to/this-pod.pem",
    "private_key": "/path/to/this-pod.key"
  }
}
```

```sh
export PYTHONPATH="$PWD"
python scripts/studio_pod.py fingerprint /path/to/serve.json
python scripts/studio_pod.py serve /path/to/serve.json
python scripts/studio_pod.py pull /path/to/pull.json
```

Set `interval_seconds` to `0` or omit it for a one-time pull. The explicit work allowlist controls the transport. The author allowlist controls who can sign approvals. Studio's existing root-key rule controls who can sign an official decision. Rotation of the relay key leaves existing authors and approval authority in place.

## Rotation and recovery

1. Prepare the replacement relay key using a new `signing_directory` and confirm its fingerprint through the same independent channel. In each receiving Studio, use **Replace key** on the existing relay entry. Keep the roster ID in the pull config.
2. Switch the serving relay to the replacement directory. A stale relay gets rejected until its active key matches the roster entry. A rejected page leaves the cursor and approval store unchanged.
3. Restart the pull. The saved cursor advances in the same SQLite transaction as the verified approvals. The same source can resume after interruption. A source restored to a state that lacks the requested cursor returns a conflict. An operator can then compare the retained work before choosing how to re-bootstrap.

Pages are bounded to 24 approvals and 12 MiB of serialized approval evidence. The receiver verifies the signed request nonce, work and prior cursor, checks each author's signature and the evidence hashes, and validates the graph and source fingerprints before committing. Large histories can span multiple pages. The portable ZIP continues to use its existing 128-approval bound.

## Reproduce the local network test

```sh
python -m pytest -q -s tests/test_studio_pod_sync.py
```

The test uses two independent data directories, processes, TLS certificates and relay signers. It provisions the same synthetic media, exercises both sync directions, and preserves a single official head after combining the branches. External hosts require a separately provisioned network endpoint and TLS certificates.
