from fastapi.testclient import TestClient

from sweeparr.main import create_app


def test_status_returns_app_name():
    client = TestClient(create_app())
    body = client.get("/api/v1/system/status").json()
    assert body["appName"] == "Sweeparr"
    assert body["version"] == "0.1.0"
