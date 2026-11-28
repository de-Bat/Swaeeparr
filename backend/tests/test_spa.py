from fastapi.testclient import TestClient

from sweeparr.main import create_app


def _client(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>SPA</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (dist / "favicon.svg").write_text("<svg/>")
    return TestClient(create_app(tmp_path / "cfg", static_path=dist))


def test_spa_fallback_and_api_404(tmp_path):
    with _client(tmp_path) as c:
        r = c.get("/candidates")
        assert r.status_code == 200 and "SPA" in r.text
        assert c.get("/").text == "<html>SPA</html>"
        assert c.get("/api/v1/nope").status_code == 404
        assert "SPA" not in c.get("/api/v1/nope").text
        assert c.get("/assets/app.js").text == "console.log(1)"
        assert c.get("/favicon.svg").text == "<svg/>"


def test_no_spa_without_dist(tmp_path):
    with TestClient(create_app(tmp_path / "cfg", static_path=tmp_path / "missing")) as c:
        assert c.get("/candidates").status_code == 404
