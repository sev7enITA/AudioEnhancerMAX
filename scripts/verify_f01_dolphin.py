#!/usr/bin/env python3
"""Display a local F01 verification result using KDE KDialog."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import unquote_to_bytes, urlsplit

from verify_f01 import SHA256, assess


TITLE = 'AudioEnhancerMAX — Verified Copy'
FIELDS = (
    ('Audio integrity', 'integrity', {
        'matches': 'Matches receipt', 'mismatch': 'Does not match',
        'unavailable': 'Unavailable', 'unchecked': 'Unchecked',
    }),
    ('Receipt signature', 'signature', {
        'valid': 'Valid Ed25519 signature', 'invalid': 'Invalid', 'unchecked': 'Unchecked',
    }),
    ('Custody chain', 'custodyChain', {
        'valid': 'Valid', 'invalid': 'Invalid', 'unchecked': 'Unchecked',
    }),
    ('Signing key', 'signerTrust', {
        'unconfirmed': 'Unconfirmed: no independent fingerprint supplied',
        'expected-key-matched': 'Matches the supplied fingerprint',
        'expected-key-mismatch': 'Does not match the supplied fingerprint',
        'unchecked': 'Unchecked',
    }),
)


def local_package(selected: str) -> Path | None:
    if selected.startswith('/'):
        path = selected
    else:
        try:
            url = urlsplit(selected)
        except ValueError:
            return None
        if url.scheme != 'file' or url.netloc not in ('', 'localhost') or url.query or url.fragment:
            return None
        path = os.fsdecode(unquote_to_bytes(url.path))
    if '\x00' in path:
        return None
    package = Path(path)
    return package if package.is_absolute() and package.suffix.lower() == '.aemverifiedcopy' else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package')
    selected = local_package(parser.parse_args().package)
    kdialog = shutil.which('kdialog')
    if not kdialog:
        parser.exit(2, 'KDialog is required. The verify_f01.py CLI is also available.\n')
    dialog = [kdialog, '--title', TITLE]
    if selected is None:
        subprocess.run([*dialog, '--error', 'Select one local .aemverifiedcopy directory.'], check=False)
        return 2

    entered = subprocess.run([
        *dialog, '--inputbox',
        'Paste the SHA-256 signing key fingerprint obtained independently.\n'
        'Leave it blank to verify with unconfirmed key trust.',
    ], check=False, capture_output=True, text=True)
    if entered.returncode:
        return 2
    expected = entered.stdout.strip().lower()
    if expected and not SHA256.fullmatch(expected):
        subprocess.run([*dialog, '--error', 'The fingerprint must contain 64 hexadecimal characters.'], check=False)
        return 2

    report = assess(selected, expected or None)
    lines = [f'{label}: {labels[report[key]]}' for label, key, labels in FIELDS]
    if 'signerSHA256' in report:
        lines.extend(('', 'Observed key SHA-256', report['signerSHA256']))
    subprocess.run([*dialog, '--msgbox', '\n'.join(lines)], check=False)
    return int(report['integrity'] != 'matches' or report['signerTrust'] == 'expected-key-mismatch')


if __name__ == '__main__':
    raise SystemExit(main())
