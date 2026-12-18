from fastapi.testclient import TestClient

from app import main


def test_usage_profile_is_reversible_and_separate_from_runtime_governance(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    client = TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 23456))
    profile_path = "/api/settings/usage-profile"
    privacy_path = "/api/settings/privacy"
    privacy = client.get(privacy_path).json()
    workspaces = client.get("/api/settings/workspaces").json()

    assert client.get(profile_path).json() is None
    for profile in ("creator", "studio", "verification", "all"):
        body = {"profile": profile}
        assert client.put(profile_path, json=body).json() == body
        assert client.get(profile_path).json() == body
        assert client.get(privacy_path).json() == privacy
        assert client.get("/api/settings/workspaces").json() == workspaces

    assert client.put(profile_path, json={"profile": "secure"}).status_code == 422
    injected_policy = {"profile": "all", "external_services_allowed": True}
    assert client.put(profile_path, json=injected_policy).status_code == 422
    assert client.get(profile_path).json() == {"profile": "all"}
    assert set(p.name for p in tmp_path.iterdir()) == {"usage-profile.json"}


def test_usage_profile_requires_a_local_same_origin_request(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    route = "/api/settings/usage-profile"
    client = TestClient(main.app, base_url="http://127.0.0.1", client=("127.0.0.1", 23456))
    foreign_origin = {"Origin": "https://example.com"}
    assert client.get(route, headers=foreign_origin).status_code == 403
    assert client.put(route, headers=foreign_origin, json={"profile": "studio"}).status_code == 403
    remote = TestClient(main.app, base_url="http://127.0.0.1", client=("192.0.2.1", 23456))
    assert remote.get(route).status_code == 403
    assert remote.put(route, json={"profile": "studio"}).status_code == 403
    assert not list(tmp_path.iterdir())
