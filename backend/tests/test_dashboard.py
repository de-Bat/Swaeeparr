from datetime import timedelta

import pytest
from sqlalchemy import select

from sweeparr import scan, tools
from sweeparr.api.dashboard import refresh_tools
from sweeparr.db import get_session
from sweeparr.http import UpstreamError
from sweeparr.models import Copy, History, Title
from sweeparr.settings_store import SettingsStore
from sweeparr.tools.base import ToolConfig, ToolStat, ToolStatus, ToolSummary, save_tool_config

API = "/api/v1"
GB = 10**9


def _status(version="1.0"):
    return ToolStatus(True, version, True, True, True, False, None, None, None, [], None)


class OkTool:
    tool_id, name = "ok", "Ok"
    supported_major, settings_shape, destructive_fields = 1, {}, {}

    def __init__(self, http, cfg):
        pass

    async def status(self):
        return _status()

    async def summary(self, hours):
        assert hours == 168
        return ToolSummary(stats=[ToolStat("Removed", 3, "number")])


class BadTool(OkTool):
    tool_id, name = "bad", "Bad"

    async def status(self):
        raise UpstreamError("bad", 500, "boom")


@pytest.fixture
def two_tools(monkeypatch):
    monkeypatch.setitem(tools.TOOLS, "ok", OkTool)
    monkeypatch.setitem(tools.TOOLS, "bad", BadTool)
    with get_session() as s:
        for tid in ("ok", "bad"):
            save_tool_config(SettingsStore(s), tid, ToolConfig(url="http://x", enabled=True))


def _map():
    with get_session() as s:
        SettingsStore(s).put(
            "media.path_mappings", [{"jellyfin_prefix": "/movies", "local_prefix": "/mnt/movies"}]
        )


def add_copies(title_id, kept=10, extra=4):
    with get_session() as s:
        s.add(Copy(title_id=title_id, jellyfin_item_id="a", path="/movies/a.mkv", res=3,
                   size_bytes=kept * GB, tracked=True, keep=True))
        s.add(Copy(title_id=title_id, jellyfin_item_id="b", path="/movies/b.mkv", res=2,
                   size_bytes=extra * GB, tracked=False, keep=False))
        s.commit()


def test_dashboard_totals_no_double_count(authed, seed):
    _map()
    uid = seed("Both", size=14 * GB, subs=["he"])  # unit size = both copies
    with get_session() as s:
        tid = s.scalars(select(Title)).first().id
    add_copies(tid, extra=4)
    # a duplicate-only title (no remove/likely unit)
    with get_session() as s:
        t = Title(kind="movie", name="Dup", year=2021, radarr_id=2)
        s.add(t)
        s.commit()
        dup_tid = t.id
    add_copies(dup_tid, extra=3)
    body = authed.get(f"{API}/dashboard").json()
    # I3: deleting "Both" through Radarr frees only Radarr's 10 GB file; its 4 GB extra copy is
    # reclaimable from Duplicates, so it counts there (once) and not in the Remove total
    assert body["totals"]["reclaimableBytes"] == 10 * GB
    assert body["totals"]["duplicatesBytes"] == 7 * GB
    both = [i for i in body["items"] if i["titleId"] == tid]
    assert len(both) == 1
    assert both[0]["sources"] == ["streaming", "duplicates"]
    assert both[0]["sizeBytes"] == 14 * GB and both[0]["unitId"] == uid
    dup = [i for i in body["items"] if i["titleId"] == dup_tid]
    assert dup[0]["sources"] == ["duplicates"] and dup[0]["sizeBytes"] == 3 * GB
    sw = body["sweeparr"]
    assert (sw["removeCount"], sw["removeBytes"], sw["duplicateGroups"]) == (1, 10 * GB, 2)
    assert sw["duplicatesBytes"] == 7 * GB


def test_dashboard_unmapped_duplicates_not_counted(authed, seed):
    seed("Both", size=5, subs=["he"])
    with get_session() as s:
        tid = s.scalars(select(Title)).first().id
    add_copies(tid)
    assert authed.get(f"{API}/dashboard").json()["totals"]["duplicatesBytes"] == 0


async def test_dashboard_tool_error_isolated(authed, app, two_tools):
    await refresh_tools(app)
    rows = {t["id"]: t for t in authed.get(f"{API}/dashboard").json()["tools"]}
    assert set(rows) == {"ok", "bad"}
    assert rows["ok"]["error"] is None and rows["ok"]["status"]["reachable"] is True
    assert rows["ok"]["summary"]["stats"][0]["label"] == "Removed" and rows["ok"]["at"]
    assert rows["bad"]["error"] and rows["bad"]["status"] is None


def test_dashboard_refresh_endpoint(authed, two_tools):
    rows = {t["id"]: t for t in authed.post(f"{API}/dashboard/refresh").json()["tools"]}
    assert rows["ok"]["status"] and rows["bad"]["error"]


def test_disabled_tool_hidden_and_not_called(authed, monkeypatch):
    monkeypatch.setitem(tools.TOOLS, "ok", OkTool)
    assert authed.post(f"{API}/dashboard/refresh").json()["tools"] == []


def test_refresh_job_registered_every_5_min(client, app):
    job = app.state.scheduler.get_job("tools")
    assert job is not None
    assert job.trigger.interval == timedelta(minutes=5)
    assert job.coalesce is True and job.max_instances == 1


def test_tasks_lists_refresh_tools(authed, two_tools):
    rows = authed.get(f"{API}/system/tasks").json()
    assert [r["name"] for r in rows] == ["Scan library", "Refresh tools"]
    assert rows[1]["nextRun"]
    assert authed.post(f"{API}/system/tasks/tools").status_code == 200
    assert authed.get(f"{API}/system/tasks").json()[1]["lastRun"]


def _hist(source, size, days_ago):
    return History(at=scan._now() - timedelta(days=days_ago), title_name="x", size_bytes=size,
                   source=source)


def test_freed_30d_excludes_older_and_tool_rows(authed):
    with get_session() as s:
        s.add_all([_hist("sweeparr", 5, 1), _hist("sweeparr", 7, 29), _hist("sweeparr", 100, 31),
                   _hist("cleanuparr", 1000, 1)])
        s.commit()
    assert authed.get(f"{API}/dashboard").json()["totals"]["freed30dBytes"] == 12


def test_history_source_filter(authed):
    with get_session() as s:
        s.add_all([_hist("sweeparr", 1, 1), _hist("cleanuparr", 2, 1), _hist("cleanuparr", 3, 2)])
        s.commit()
    body = authed.get(f"{API}/history?source=cleanuparr").json()
    assert body["total"] == 2 and {i["source"] for i in body["items"]} == {"cleanuparr"}
    assert body["items"][0]["kind"] == "delete"
    assert authed.get(f"{API}/history").json()["total"] == 3


def test_widget_backward_compatible(authed, seed):
    seed("A", size=100, subs=["he"])
    with get_session() as s:
        s.add(_hist("sweeparr", 9, 1))
        s.commit()
    body = authed.get(f"{API}/widget").json()
    assert body["reclaimableBytes"] == 100 and body["removeCount"] == 1
    assert body["likelyBytes"] == 0 and body["likelyCount"] == 0
    assert body["duplicatesBytes"] == 0 and body["freed30dBytes"] == 9


def test_dashboard_counts_radarr_file_once_for_split_movie(authed, seed):
    """I3/I8: two Jellyfin items of one movie, both Remove: Radarr's file counted once."""
    seed("A", size=10 * GB, subs=["he"])
    seed("A2", size=4 * GB, subs=["he"])
    with get_session() as s:
        t1, t2 = s.scalars(select(Title).order_by(Title.id)).all()
        t1.tmdb_id = t2.tmdb_id = 555
        s.add(Copy(title_id=t1.id, jellyfin_item_id="a", path="/movies/a.mkv", res=2,
                   size_bytes=10 * GB, tracked=True, keep=True))
        s.add(Copy(title_id=t2.id, jellyfin_item_id="b", path="/movies/b.mkv", res=1,
                   size_bytes=4 * GB, tracked=False, keep=False))
        s.commit()
    body = authed.get(f"{API}/dashboard").json()
    assert body["totals"]["reclaimableBytes"] == 10 * GB
    assert body["sweeparr"]["removeCount"] == 2 and body["sweeparr"]["duplicateGroups"] == 1


def test_tools_job_first_run_at_startup(monkeypatch, tmp_path):
    """I4: the tools cache is filled at startup, not 5 minutes later."""
    from datetime import datetime

    from fastapi.testclient import TestClient

    from sweeparr import scheduler as sched
    from sweeparr.main import create_app

    seen = {}
    original = sched.AsyncIOScheduler.add_job

    def spy(self, func, trigger=None, *args, **kw):
        seen[kw.get("id")] = kw
        return original(self, func, trigger, *args, **kw)

    monkeypatch.setattr(sched.AsyncIOScheduler, "add_job", spy)
    with TestClient(create_app(tmp_path)):
        pass
    first = seen["tools"]["next_run_time"]
    assert abs((datetime.now(first.tzinfo) - first).total_seconds()) < 60
    assert "next_run_time" not in seen["scan"]
