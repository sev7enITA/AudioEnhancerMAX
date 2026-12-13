#!/usr/bin/env python3
"""Run the Studio pod pilot with an explicit local JSON configuration."""

import argparse
import json
from pathlib import Path
import sys
import time

from app.services import project_studio as studio, studio_file_identity as identity
from app.services import studio_pod_sync as pods


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('serve', 'pull', 'fingerprint'))
    parser.add_argument('config', type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'), object_pairs_hook=identity.unique_fields)
    signing_dir = Path(config['signing_directory']) if 'signing_directory' in config else studio.studio_root() / 'pod-signing'
    if args.action == 'fingerprint':
        print(identity.key_fingerprint(identity.signing_key(signing_dir)))
        return
    credentials = config['tls']
    context = pods.tls_context(credentials['ca'], credentials['certificate'], credentials['private_key'],
                               server=args.action == 'serve')
    if args.action == 'serve':
        with pods.pod_server(config.get('bind', '127.0.0.1'), config['port'], context,
                             config['peers'], signing_dir) as server:
            print(f'Listening on {server.server_address[0]}:{server.server_port}', flush=True)
            server.serve_forever()
        return
    policy = pods.WorkPolicy(config['work'], config['root'], frozenset(config['authors']))
    interval = config.get('interval_seconds', 0)
    if interval < 0:
        raise ValueError('The pull interval must be non-negative.')
    while True:
        try:
            result = pods.sync(config['origin'], context, config['server_certificate_sha256'], policy,
                               config['expected_signer'], max_pages=config.get('max_pages', 100))
            print(json.dumps(result), flush=True)
        except (OSError, ValueError) as error:
            if not interval:
                raise
            print(f'Pull paused. {error}', file=sys.stderr, flush=True)
        if not interval:
            return
        time.sleep(interval)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
