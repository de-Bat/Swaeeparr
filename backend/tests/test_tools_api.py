import pytest
from sqlalchemy import select

from sweeparr import tools
from sweeparr.db import get_session
from sweeparr.http import UpstreamError
from sweeparr.models import History
from sweeparr.settings_store import SettingsStore
from sweeparr.tools.base import (
    SaveResult,
    SettingsResult,
    ToolConfig,
    ToolJob,
    ToolStatus,
    ToolSummary,
    save_tool_config,
)

API = "/api/v1"
CONFIRM = "Dry run off: Fake will really delete files"
CONFIRM_ZERO = "Interval 0: Fake will run constantly"


class FakeTool:
    tool_id = "fake"
    name = "Fake"
    supported_major = 2
    needs_login = True
    settings_shape = {"general": {"dryRun": "bool", "interval": "int"}}
    destructive_fields = {"general.dryRun=false": CONFIRM, "general.interval=0": CONFIRM_ZERO}

    version = "2.1.0"
    values: dict = {}
    fail = False
    calls: list = []
    writable = True
    job_confirm: list = []  # texts confirm_for_job returns

    def __init__(self, http, cfg: ToolConfig):
        self.cfg = cfg

    def _check(self):
        if FakeTool.fail:
            raise UpstreamError("fake", 500, "boom")

    async def test(self) -> str:
        self._check()
        return f"Fake {FakeTool.version}"

    async def status(self) -> ToolStatus:
        self._check()
        return ToolStatus(
            reachable=True,
            version=FakeTool.version,
            supported=True,
            writable=FakeTool.writable,
            dry_run=FakeTool.values["general"]["dryRun"],
            running=False,
            last_run=None,
            next_run=None,
            last_result=None,
            jobs=[ToolJob(id="queue_cleaner", name="Queue cleaner", enabled=True, can_toggle=True, can_run=True)],
            error=None,
        )

    async def summary(self, hours: int) -> ToolSummary:
        return ToolSummary(stats=[])

    async def run(self, job_id):
        self._check()
        FakeTool.calls.append(("run", job_id))
        return "started"

    async def set_job_enabled(self, job_id, on):
        FakeTool.calls.append(("toggle", job_id, on))

    async def confirm_for_job(self, job_id, enabled):
        FakeTool.calls.append(("confirm", job_id, enabled))
        return list(FakeTool.job_confirm)

    async def get_settings(self) -> SettingsResult:
        self._check()
        return SettingsResult(values=FakeTool.values, writable=True, reason=None)

    async def put_settings(self, changes: dict) -> SaveResult:
        FakeTool.calls.append(("put", changes))
        for section, fields in changes.items():
            FakeTool.values[section].update(fields)
        return SaveResult(values=FakeTool.values, mismatches=[])


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setitem(tools.TOOLS, "fake", FakeTool)
    FakeTool.version = "2.1.0"
    FakeTool.values = {"general": {"dryRun": True, "interval": 5}}
    FakeTool.fail = False
    FakeTool.calls = []
    FakeTool.writable = True
    FakeTool.job_confirm = []
    monkeypatch.delattr(FakeTool, "safe_across_versions", raising=False)
    return FakeTool


def _configure(enabled=True, **kw):
    cfg = {"url": "http://fake", "api_key": "key-1", "username": None, "password": None}
    cfg.update(kw)
    with get_session() as s:
        save_tool_config(SettingsStore(s), "fake", ToolConfig(enabled=enabled, **cfg))


def _history():
    with get_session() as s:
        return s.scalars(select(History).order_by(History.id)).all()


def test_list_tools(authed, fake):
    rows = authed.get(f"{API}/tools").json()
    assert {"id": "fake", "name": "Fake", "enabled": False, "configured": False} in rows
    _configure()
    rows = authed.get(f"{API}/tools").json()
    assert {"id": "fake", "name": "Fake", "enabled": True, "configured": True} in rows


def test_tools_require_auth(client, fake):
    client.post(f"{API}/auth/setup", json={"username": "owner", "password": "secret-pw"})
    client.post(f"{API}/auth/logout")
    assert client.get(f"{API}/tools").status_code == 401


def test_unknown_tool_404(authed, fake):
    assert authed.get(f"{API}/tools/nope/config").status_code == 404
    assert authed.get(f"{API}/tools/nope/status").status_code == 404


def test_config_secrets_masked_and_preserved(authed, fake):
    r = authed.put(
        f"{API}/tools/fake/config",
        json={"url": "http://fake", "apiKey": "key-1", "username": "u", "password": "pw", "enabled": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body == {
        "url": "http://fake",
        "apiKey": "********",
        "username": "********",
        "password": "********",
        "enabled": True,
        "needsLogin": True,
        "yamlWarningAck": False,
    }
    assert authed.get(f"{API}/tools/fake/config").json() == body
    r = authed.put(
        f"{API}/tools/fake/config",
        json={"url": "http://fake2", "apiKey": "********", "username": "********", "password": "********", "enabled": True},
    )
    assert r.status_code == 200
    with get_session() as s:
        stored = SettingsStore(s).get("tool.fake")
    assert stored["url"] == "http://fake2"
    assert (stored["api_key"], stored["username"], stored["password"]) == ("key-1", "u", "pw")


def test_config_yaml_warning_ack_remembered(authed, fake):
    body = {"url": "http://fake", "apiKey": "key-1", "enabled": True}
    assert authed.put(f"{API}/tools/fake/config", json=body).json()["yamlWarningAck"] is False
    r = authed.put(f"{API}/tools/fake/config", json={**body, "apiKey": "********", "ackYamlWarning": True})
    assert r.status_code == 200
    assert r.json()["yamlWarningAck"] is True
    with get_session() as s:
        store = SettingsStore(s)
        assert store.get("tools.fake.yaml_warning_ack") is True
        assert store.get("tool.fake")["api_key"] == "key-1"
    # a later save without the flag (e.g. from the Connect page) keeps the acknowledgement
    authed.put(f"{API}/tools/fake/config", json=body)
    assert authed.get(f"{API}/tools/fake/config").json()["yamlWarningAck"] is True


def test_disabled_tool_409(authed, fake):
    _configure(enabled=False)
    for method, path, body in (
        ("get", "status", None),
        ("post", "test", None),
        ("post", "run", {}),
        ("post", "jobs/queue_cleaner", {"enabled": False}),
        ("get", "settings", None),
        ("put", "settings", {"changes": {}, "confirmed": []}),
    ):
        kw = {} if body is None else {"json": body}
        r = getattr(authed, method)(f"{API}/tools/fake/{path}", **kw)
        assert r.status_code == 409, path
        assert r.json()["detail"] == "Tool is not enabled"
    assert fake.calls == []


def test_test_endpoint(authed, fake):
    _configure()
    assert authed.post(f"{API}/tools/fake/test").json() == {"ok": True, "message": "Fake 2.1.0"}
    fake.fail = True
    r = authed.post(f"{API}/tools/fake/test").json()
    assert r["ok"] is False and "boom" in r["message"]


def test_status_camel_case(authed, fake):
    _configure()
    body = authed.get(f"{API}/tools/fake/status").json()
    assert body["version"] == "2.1.0" and body["dryRun"] is True
    assert body["jobs"][0] == {
        "id": "queue_cleaner",
        "name": "Queue cleaner",
        "enabled": True,
        "canToggle": True,
        "canRun": True,
    }


def test_status_upstream_error_502(authed, fake):
    _configure()
    fake.fail = True
    r = authed.get(f"{API}/tools/fake/status")
    assert r.status_code == 502
    assert "boom" in r.json()["detail"]


def test_settings_get_applies_guard(authed, fake):
    _configure()
    body = authed.get(f"{API}/tools/fake/settings").json()
    assert body == {"values": {"general": {"dryRun": True, "interval": 5}}, "writable": True, "reason": None}
    fake.version = "3.0.0"
    body = authed.get(f"{API}/tools/fake/settings").json()
    assert body["writable"] is False and "3.x is not supported" in body["reason"]


def test_settings_put_requires_confirm(authed, fake):
    _configure()
    changes = {"general": {"dryRun": False, "interval": 5}}
    r = authed.put(f"{API}/tools/fake/settings", json={"changes": changes, "confirmed": []})
    assert r.status_code == 409
    assert r.json() == {"needsConfirm": [CONFIRM]}
    assert not any(c[0] == "put" for c in fake.calls)
    r = authed.put(f"{API}/tools/fake/settings", json={"changes": changes, "confirmed": [CONFIRM]})
    assert r.status_code == 200
    assert r.json() == {"values": {"general": {"dryRun": False, "interval": 5}}, "mismatches": []}
    assert ("put", {"general": {"dryRun": False}}) in fake.calls  # only changed fields sent
    rows = _history()
    assert rows[-1].kind == "tool_settings" and rows[-1].source == "fake"
    assert rows[-1].title_name == "Fake"
    assert rows[-1].actions_json == ["Settings: general.dryRun true → false"]


def test_settings_put_read_only_409(authed, fake):
    _configure()
    fake.version = "3.0.0"
    r = authed.put(
        f"{API}/tools/fake/settings",
        json={"changes": {"general": {"interval": 9}}, "confirmed": []},
    )
    assert r.status_code == 409
    assert "3.x is not supported" in r.json()["readOnly"]
    assert not any(c[0] == "put" for c in fake.calls)
    assert _history() == []


def test_run_writes_history_with_source(authed, fake):
    _configure()
    r = authed.post(f"{API}/tools/fake/run", json={"jobId": "queue_cleaner"})
    assert r.status_code == 200 and r.json() == {"message": "started"}
    assert ("run", "queue_cleaner") in fake.calls
    r = authed.post(f"{API}/tools/fake/jobs/queue_cleaner", json={"enabled": False})
    assert r.status_code == 200
    assert ("toggle", "queue_cleaner", False) in fake.calls
    rows = _history()
    assert [(h.source, h.kind, h.title_name) for h in rows] == [
        ("fake", "tool_run", "Fake"),
        ("fake", "tool_toggle", "Fake"),
    ]
    assert rows[0].actions_json == ["Run now: queue_cleaner"]
    assert rows[1].actions_json == ["Disable job: queue_cleaner"]


@pytest.mark.parametrize("job_id", ["../configuration/strikes/purge?x=", "a..b", "..", "a/b", "bad id", "a?b", ""])
def test_run_rejects_unsafe_job_id(authed, fake, job_id):
    _configure()
    r = authed.post(f"{API}/tools/fake/run", json={"jobId": job_id})
    assert r.status_code == 422
    assert fake.calls == [] and _history() == []


@pytest.mark.parametrize("job_id", ["a..b", "..x", "bad%20id", "a%3Fb", "a;b"])
def test_toggle_rejects_unsafe_job_id(authed, fake, job_id):
    _configure()
    r = authed.post(f"{API}/tools/fake/jobs/{job_id}", json={"enabled": True})
    assert r.status_code == 422
    assert fake.calls == [] and _history() == []


@pytest.mark.parametrize(
    "changes",
    [{"general": None}, {"general": "x"}, {"general": {"bogus": 1}}, {"general": {"dryRun": "off"}},
     {"general": {"dryRun": None}}],  # I9: null would skip the dryRun=false confirm
)
def test_settings_put_rejects_off_shape_changes_422(authed, fake, changes):
    _configure()
    r = authed.put(f"{API}/tools/fake/settings", json={"changes": changes, "confirmed": [CONFIRM]})
    assert r.status_code == 422
    assert not any(c[0] == "put" for c in fake.calls)
    assert _history() == []


def test_settings_put_whole_float_for_int_field_needs_confirm_and_saves_int(authed, fake):
    _configure()
    changes = {"general": {"interval": 0.0}}
    r = authed.put(f"{API}/tools/fake/settings", json={"changes": changes, "confirmed": []})
    assert r.status_code == 409
    assert r.json() == {"needsConfirm": [CONFIRM_ZERO]}
    assert not any(c[0] == "put" for c in fake.calls)
    r = authed.put(f"{API}/tools/fake/settings", json={"changes": changes, "confirmed": [CONFIRM_ZERO]})
    assert r.status_code == 200
    sent = [c[1] for c in fake.calls if c[0] == "put"]
    assert sent == [{"general": {"interval": 0}}]
    assert type(sent[0]["general"]["interval"]) is int


# ---- run / toggle: confirm (I5), version guard (I6), cache refresh (I4) ------------------------

RUN_CONFIRM = "Running Queue cleaner: dry run is off, so Fake will really remove downloads"


def _acted(fake):
    return [c for c in fake.calls if c[0] in ("run", "toggle")]


@pytest.mark.parametrize(
    "path,body,expected",
    [
        ("run", {"jobId": "queue_cleaner"}, ("confirm", "queue_cleaner", None)),
        ("run", {}, ("confirm", None, None)),
        ("jobs/queue_cleaner", {"enabled": True}, ("confirm", "queue_cleaner", True)),
    ],
)
def test_run_and_toggle_need_confirm(authed, fake, path, body, expected):
    _configure()
    fake.job_confirm = [RUN_CONFIRM]
    r = authed.post(f"{API}/tools/fake/{path}", json=body)
    assert r.status_code == 409 and r.json() == {"needsConfirm": [RUN_CONFIRM]}
    assert expected in fake.calls and _acted(fake) == [] and _history() == []
    r = authed.post(f"{API}/tools/fake/{path}", json={**body, "confirmed": ["something else"]})
    assert r.status_code == 409 and _acted(fake) == []
    r = authed.post(f"{API}/tools/fake/{path}", json={**body, "confirmed": [RUN_CONFIRM]})
    assert r.status_code == 200 and len(_acted(fake)) == 1 and len(_history()) == 1


@pytest.mark.parametrize("path,body", [("run", {}), ("jobs/queue_cleaner", {"enabled": False})])
def test_run_and_toggle_refused_when_version_not_writable(authed, fake, path, body):
    _configure()
    fake.writable, fake.version = False, "3.0.0"
    r = authed.post(f"{API}/tools/fake/{path}", json=body)
    assert r.status_code == 409
    assert r.json() == {"readOnly": "Fake 3.0.0 is not supported by this Sweeparr — use Fake directly"}
    assert _acted(fake) == [] and _history() == []
    fake.safe_across_versions = True
    assert authed.post(f"{API}/tools/fake/{path}", json=body).status_code == 200
    assert len(_acted(fake)) == 1


def _cached(tool_id="fake"):
    with get_session() as s:
        return SettingsStore(s).get(f"tool_status.{tool_id}")


@pytest.mark.parametrize("path,body", [("run", {}), ("jobs/queue_cleaner", {"enabled": True})])
def test_run_and_toggle_refresh_tool_cache(authed, fake, path, body):
    _configure()
    assert _cached() is None
    assert authed.post(f"{API}/tools/fake/{path}", json=body).status_code == 200
    cached = _cached()
    assert cached["at"] and cached["status"]["version"] == "2.1.0"


def test_saving_enabled_config_refreshes_tool(authed, fake):
    body = {"url": "http://fake", "apiKey": "k", "enabled": False}
    assert authed.put(f"{API}/tools/fake/config", json=body).status_code == 200
    assert _cached() is None  # disabled: nothing fetched
    assert authed.put(f"{API}/tools/fake/config", json={**body, "enabled": True}).status_code == 200
    assert _cached()["status"]["reachable"] is True
