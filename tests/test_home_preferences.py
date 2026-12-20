from fastapi.testclient import TestClient

from app import main


def test_home_previews_are_local_and_persist_without_changing_the_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    route = "/api/settings/home-preferences"
    local = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 23500))
    restarted = TestClient(main.app, base_url="http://127.0.0.1:8010", client=("127.0.0.1", 23501))
    remote = TestClient(main.app, base_url="http://127.0.0.1:8000", client=("192.0.2.1", 23500))
    foreign_origin = {"Origin": "https://example.com"}

    assert local.get(route).json() == {"hide_previews": False}
    assert remote.get(route).status_code == 403
    assert local.put(route, headers=foreign_origin, json={"hide_previews": False}).status_code == 403
    assert local.put(route, json={"hide_previews": "false"}).status_code == 422
    assert local.put(route, json={"hide_previews": True}).json() == {"hide_previews": True}
    assert restarted.get(route).json() == {"hide_previews": True}
    assert local.get("/api/settings/usage-profile").json() is None

    (tmp_path / "home-preferences.json").write_text("invalid", encoding="utf-8")
    assert restarted.get(route).status_code == 503
    assert restarted.put(route, json={"hide_previews": False}).json() == {"hide_previews": False}
