"""Regression coverage for the F06 offline launch boundary and signed report."""
import copy
import os

from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services import offline_inventory, runtime_settings

PREFERENCES = {
    "external_services_allowed": True,
    "ollama_editorial_allowed": True,
    "trusted_lan_processing_allowed": True,
}


def test_offline_launch_is_reversible_and_inventory_is_bound(tmp_path, monkeypatch):
    monkeypatch.setattr(offline_inventory, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime_settings, "RUNTIME_SETTINGS_FILE", tmp_path / "saved.json")
    monkeypatch.setenv("AEMAX_OFFLINE_PROFILE", "1")
    runtime_settings.save_runtime_settings(PREFERENCES)
    local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 18831))
    assert local.get("/api/settings/privacy").json()["status"] == "offline-profile"
    assert local.patch("/api/settings/privacy", json=PREFERENCES).status_code == 409
    assert not any(runtime_settings.load_runtime_settings().values())
    path = "/api/system/offline-inventory"
    assert local.post(path, headers={"Origin": "https://example.invalid"}).status_code == 403
    response = local.post(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    evidence = response.json()
    assert evidence["inventory"]["policy"] == {
        "launch_profile": "offline",
        "effective_permissions": dict.fromkeys(PREFERENCES, False),
        "egress_measurement": "not-performed-by-inventory",
    }
    assert evidence["inventory"]["application"]["version"]
    assert evidence["inventory"]["source_provenance"] == {
        "revision": None, "worktree": "unavailable", "origin": None,
    }
    assert evidence["inventory"]["offline_policy_probe"]["test"] == "same-process-unix-socket-connect"
    assert evidence["inventory"]["models"]
    assert evidence["inventory"]["components"]["ffmpeg_libraries"]
    assert str(tmp_path) not in response.text
    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(response.content)
    proof = offline_inventory.verify_file(receipt)
    assert proof["trust"] == "not-established"
    assert offline_inventory.verify_file(receipt, proof["fingerprint"])["trust"] == "fingerprint-matched"
    assert offline_inventory.verify_file(receipt, "0" * 64)["trust"] == "fingerprint-mismatch"
    secret_key = tmp_path / "offline-inventory-key/ed25519.key"
    assert os.stat(secret_key).st_mode & 0o077 == 0
    tampered = copy.deepcopy(evidence)
    tampered["inventory"]["policy"]["effective_permissions"]["trusted_lan_processing_allowed"] = True
    with pytest.raises(ValueError):
        offline_inventory.verify(tampered)
    receipt.write_text(response.text.replace('"schema":', '"schema":"invalid","schema":', 1))
    with pytest.raises(ValueError, match="ambiguous"):
        offline_inventory.verify_file(receipt)
    assert local.post(
        "/api/tts/voice-pack", headers={"Origin": "http://127.0.0.1"}, json={"mode": "download"}
    ).status_code == 422
    monkeypatch.delenv("AEMAX_OFFLINE_PROFILE")
    assert runtime_settings.load_runtime_settings() == PREFERENCES


def test_bundle_source_provenance_ignores_environment_and_validates_fields(tmp_path, monkeypatch):
    import plistlib

    from app.services import offline_inventory

    app = tmp_path / "AudioEnhancerMAX.app" / "Contents"
    executable = app / "MacOS" / "AudioEnhancerMAX"
    executable.parent.mkdir(parents=True)
    plist = app / "Info.plist"
    monkeypatch.setattr(offline_inventory.sys, "platform", "darwin")
    monkeypatch.setattr(offline_inventory.sys, "frozen", True, raising=False)
    monkeypatch.setattr(offline_inventory.sys, "executable", str(executable))
    monkeypatch.setenv("AEMAX_SOURCE_COMMIT", "1" * 40)
    expected = "a" * 40
    plist.write_bytes(plistlib.dumps({"AEMAXSourceRevision": expected, "AEMAXSourceState": "clean"}))
    assert offline_inventory._source_provenance() == {
        "revision": expected, "worktree": "clean", "origin": "build-time-git-status",
    }
    plist.write_bytes(plistlib.dumps({"AEMAXSourceRevision": "invalid", "AEMAXSourceState": "clean"}))
    assert offline_inventory._source_provenance()["revision"] is None
