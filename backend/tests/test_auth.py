import pytest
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
    with TestClient(app, base_url="http://192.168.1.5:7979", client=("192.168.1.5", 5000)) as c:
        assert c.get(f"{API}/candidates").status_code == 401  # bypass defaults off
        with get_session() as s:
            SettingsStore(s).put("auth.local_bypass", True)
        assert c.get(f"{API}/candidates").status_code == 200
    with TestClient(app, base_url="http://192.168.1.5:7979", client=("8.8.8.8", 5000)) as c:
        assert c.get(f"{API}/candidates").status_code == 401


def test_method_none_allows_everyone(app):
    with TestClient(app, base_url="http://localhost:7979") as c:
        with get_session() as s:
            SettingsStore(s).put("auth.method", "none")
        assert c.get(f"{API}/candidates").status_code == 200


def test_method_none_rejects_foreign_host_header(app):
    with TestClient(app, base_url="http://evil.example") as c:
        with get_session() as s:
            SettingsStore(s).put("auth.method", "none")
        r = c.get(f"{API}/candidates")
        assert r.status_code == 401 and r.json()["detail"] == "host not allowed"


def test_local_bypass_rejects_foreign_host_header(app):
    with TestClient(app, base_url="http://evil.example", client=("192.168.1.5", 5000)) as c:
        with get_session() as s:
            SettingsStore(s).put("auth.local_bypass", True)
        r = c.get(f"{API}/candidates")
        assert r.status_code == 401 and r.json()["detail"] == "host not allowed"
    with TestClient(app, base_url="http://192.168.1.5:7979", client=("192.168.1.5", 5000)) as c:
        assert c.get(f"{API}/candidates").status_code == 200
    with TestClient(app, base_url="http://[::1]:7979", client=("127.0.0.1", 5000)) as c:
        assert c.get(f"{API}/candidates").status_code == 200


def test_allowed_hosts_setting_admits_named_host(app):
    with TestClient(app, base_url="http://sweeparr.lan:7979", client=("192.168.1.5", 5000)) as c:
        with get_session() as s:
            SettingsStore(s).put("auth.local_bypass", True)
        assert c.get(f"{API}/candidates").status_code == 401
        with get_session() as s:
            SettingsStore(s).put("auth.allowed_hosts", ["Sweeparr.LAN"])
        assert c.get(f"{API}/candidates").status_code == 200


def test_host_check_does_not_affect_api_key_or_session(app):
    with TestClient(app, base_url="http://evil.example") as c:
        with get_session() as s:
            SettingsStore(s).put("auth.method", "none")
            key = SettingsStore(s).get("auth.api_key")
        assert c.get(f"{API}/candidates", headers={"X-Api-Key": key}).status_code == 200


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


HDR = {"X-Sweeparr-Request": "1"}


@pytest.mark.parametrize(
    "header", ["X-Forwarded-For", "Forwarded", "X-Real-IP", "X-Forwarded-Host"]
)
def test_local_bypass_ignored_when_forwarded_headers_present(app, header):
    with TestClient(app, base_url="http://192.168.1.5:7979", client=("192.168.1.5", 5000)) as c:
        with get_session() as s:
            SettingsStore(s).put("auth.local_bypass", True)
        assert c.get(f"{API}/candidates").status_code == 200
        assert c.get(f"{API}/candidates", headers={header: "1.2.3.4"}).status_code == 401


def test_cookie_post_without_custom_header_is_403(authed):
    key = authed.get(f"{API}/settings/general/apikey").json()["apiKey"]
    authed.headers.pop("X-Sweeparr-Request")
    r = authed.post(f"{API}/settings/general/apikey/regenerate")
    assert r.status_code == 403 and "X-Sweeparr-Request" in r.json()["detail"]
    assert authed.get(f"{API}/settings/general/apikey").json()["apiKey"] == key
    # auth routes are guarded too
    assert authed.post(f"{API}/auth/logout").status_code == 403
    assert authed.post(f"{API}/auth/login", json={"username": "a", "password": "b"}).status_code == 403


def test_bypass_post_without_custom_header_is_403(app, seed):
    uid = seed("Maybe", subs=None, service="prime_video")
    with TestClient(app, base_url="http://192.168.1.5:7979", client=("192.168.1.5", 5000)) as c:
        with get_session() as s:
            SettingsStore(s).put("auth.local_bypass", True)
        assert c.post(f"{API}/units/{uid}/confirm").status_code == 403
        assert c.post(f"{API}/units/{uid}/confirm", headers=HDR).status_code == 200


def test_api_key_post_needs_no_custom_header(app):
    with TestClient(app) as c:
        with get_session() as s:
            key = SettingsStore(s).get("auth.api_key")
        r = c.post(f"{API}/settings/general/apikey/regenerate", headers={"X-Api-Key": key})
        assert r.status_code == 200
