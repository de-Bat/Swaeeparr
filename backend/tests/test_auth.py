from fastapi.testclient import TestClient

from sweeparr.db import get_session
from sweeparr.settings_store import SettingsStore

API = "/api/v1"


def test_unauthenticated_request_401(client):
    assert client.get(f"{API}/candidates").status_code == 401
    assert client.get(f"{API}/system/status").status_code == 200  # open
    assert client.get(f"{API}/auth/state").json()["needsSetup"] is True


def test_api_key_header_and_query_accepted(client):
    with get_session() as s:
        key = SettingsStore(s).get("auth.api_key")
    assert len(key) == 32 and int(key, 16) >= 0
    assert client.get(f"{API}/candidates", headers={"X-Api-Key": key}).status_code == 200
    assert client.get(f"{API}/candidates", params={"apikey": key}).status_code == 200
    assert client.get(f"{API}/candidates", headers={"X-Api-Key": "nope"}).status_code == 401


def test_local_bypass_allows_192_168(app):
    with TestClient(app, client=("192.168.1.5", 5000)) as c:
        assert c.get(f"{API}/candidates").status_code == 401  # bypass defaults off
        with get_session() as s:
            SettingsStore(s).put("auth.local_bypass", True)
        assert c.get(f"{API}/candidates").status_code == 200
    with TestClient(app, client=("8.8.8.8", 5000)) as c:
        assert c.get(f"{API}/candidates").status_code == 401


def test_method_none_allows_everyone(client):
    with get_session() as s:
        SettingsStore(s).put("auth.method", "none")
    assert client.get(f"{API}/candidates").status_code == 200


def test_setup_then_login(client):
    body = {"username": "owner", "password": "secret-pw"}
    assert client.post(f"{API}/auth/setup", json=body).status_code == 200
    assert client.post(f"{API}/auth/setup", json=body).status_code == 409
    client.post(f"{API}/auth/logout")
    assert client.get(f"{API}/candidates").status_code == 401
    assert client.post(f"{API}/auth/login", json={**body, "password": "bad"}).status_code == 401
    r = client.post(f"{API}/auth/login", json=body)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "sweeparr_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "max-age=2592000" in cookie
    assert client.get(f"{API}/candidates").status_code == 200
    state = client.get(f"{API}/auth/state").json()
    assert state == {"needsSetup": False, "authenticated": True, "method": "forms"}


def test_forged_cookie_rejected(client):
    client.cookies.set("sweeparr_session", "1.abc.def")
    assert client.get(f"{API}/candidates").status_code == 401
