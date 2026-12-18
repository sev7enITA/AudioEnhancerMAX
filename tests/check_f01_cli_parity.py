"""Compare the portable CLI with the bundled macOS native verifier."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def package_files(folder):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.glob("*") if path.is_file()}


def check(native, fixture, portable):
    fixture = Path(fixture).resolve()
    sources = sorted(fixture.glob("Verified Copy *.aemverifiedcopy"))
    assert len(sources) >= 3
    with tempfile.TemporaryDirectory(prefix="f01-parity-") as directory:
        root = Path(directory)
        vectors = []
        for source in sources:
            raw = json.loads((source / "Receipt.json").read_text())
            expected = raw["signerSHA256"]
            vectors.extend([(source, [], True, None), (source, ["--expect-signer", expected], True, None),
                            (source, ["--expect-signer", "0" * 64], False, "expected-key-mismatch")])

        source = sources[0]
        changed_audio = root / "changed-audio.aemverifiedcopy"
        shutil.copytree(source, changed_audio)
        audio = next(changed_audio.glob("Audio.*"))
        altered = bytearray(audio.read_bytes())
        altered[-1] ^= 1
        audio.write_bytes(altered)
        vectors.append((changed_audio, [], False, "mismatch"))

        changed_signature = root / "changed-signature.aemverifiedcopy"
        shutil.copytree(source, changed_signature)
        receipt_path = changed_signature / "Receipt.json"
        receipt = json.loads(receipt_path.read_text())
        receipt["signature"] = ("A" if receipt["signature"][0] != "A" else "B") + receipt["signature"][1:]
        receipt_path.write_text(json.dumps(receipt))
        vectors.append((changed_signature, [], False, "invalid"))

        rogue_copy = root / "symlink-audio.aemverifiedcopy"
        shutil.copytree(source, rogue_copy)
        audio = next(rogue_copy.glob("Audio.*"))
        audio.unlink()
        audio.symlink_to(source / audio.name)
        vectors.append((rogue_copy, [], False, "unavailable"))

        expected_fields = ["acquisitionID", "bytes", "sha256", "signerSHA256", "signerTrust", "eventsVerified"]
        for package, controls, pass_expected, failure in vectors:
            before = package_files(package)
            mac = subprocess.run([native, str(package), *controls], text=True, capture_output=True, timeout=15)
            local = subprocess.run([sys.executable, portable, str(package), *controls],
                                   text=True, capture_output=True, timeout=15)
            assert (mac.returncode == local.returncode == 0) == pass_expected
            assert bool(mac.returncode) == bool(local.returncode)
            report = json.loads(local.stdout)
            if pass_expected:
                native_report = json.loads(mac.stdout)
                assert {key: report[key] for key in expected_fields} == native_report
                assert report["signature"] == "valid" and report["custodyChain"] == "valid"
            else:
                assert failure in (report["integrity"], report["signature"], report["signerTrust"])
            assert package_files(package) == before
    print(f"PASS {len(vectors)} F01 corpus vectors match native decisions and confirmed result fields. Files unchanged.")


if __name__ == "__main__":
    check(*sys.argv[1:])
