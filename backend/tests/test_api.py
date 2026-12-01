import asyncio
import time
from datetime import datetime

import httpx
import pytest
from sqlalchemy import select

from sweeparr import scan
from sweeparr.api import deps, system
from sweeparr.clients.justwatch import JWTitle
from sweeparr.db import get_session
from sweeparr.domain import Res, offer_from_json
from sweeparr.http import UpstreamError
from sweeparr.models import History, Service, Unit
from sweeparr.scan import Clients
from sweeparr.settings_store import SettingsStore

API = "/api/v1"


def test_candidates_sorted_by_size_desc(authed, seed):
    seed("Small", size=10, subs=["he"])
    seed("Big", size=900, subs=["he"])
    seed("Mid", size=50, subs=None, service="prime_video")  # likely
    seed("Kept", size=5000, presentation=Res.SD)  # keep: worse quality
    rows = authed.get(f"{API}/candidates").json()
    assert [r["title"] for r in rows] == ["Big", "Mid", "Small"]
    assert authed.get(f"{API}/candidates?sort=size&dir=asc").json()[0]["title"] == "Small"
    only = authed.get(f"{API}/candidates?verdict=remove").json()
    assert {r["verdict"] for r in only} == {"remove"}
    by_title = authed.get(f"{API}/candidates?sort=title&dir=asc").json()
    assert [r["title"] for r in by_title] == ["Big", "Mid", "Small"]
    r = rows[0]
    assert r["offer"]["service"] == "Netflix" and r["offer"]["url"] == "http://nf/x"
    assert r["local"] == {"res": "HD", "hdr": False, "hebrewSubs": None}
    assert r["sizeBytes"] == 900 and r["kind"] == "movie" and r["posterUrl"] == "http://p/x.jpg"
    assert {"unitId", "titleId", "year", "season", "checks", "reason"} <= set(r)


def test_grouped_series(authed, seed):
    u1 = seed("Show", kind="series", season=1, size=10, subs=["he"], ended=True)
    with get_session() as s:
        tid = s.get(Unit, u1).title_id
    seed("Show", kind="series", season=2, size=20, subs=["he"], title_id=tid)
    groups = authed.get(f"{API}/candidates/grouped").json()
    assert len(groups) == 1 and groups[0]["title"] == "Show"
    assert groups[0]["ended"] is True and groups[0]["wholeSeriesEligible"] is True
    assert [u["season"] for u in groups[0]["units"]] == [1, 2]
    seed("Other", kind="series", season=1, subs=None, ended=True, service="prime_video")  # likely only
    other = [g for g in authed.get(f"{API}/candidates/grouped").json() if g["title"] == "Other"]
    assert other[0]["wholeSeriesEligible"] is False


def test_confirm_turns_likely_into_remove(authed, seed):
    uid = seed("Maybe", subs=None, service="prime_video")
    assert authed.get(f"{API}/library").json()[0]["verdict"] == "likely_remove"
    r = authed.post(f"{API}/units/{uid}/confirm")
    assert r.status_code == 200 and r.json()["verdict"] == "remove"
    with get_session() as s:
        u = s.get(Unit, uid)
        assert u.user_confirmed is True and u.confirmed_assumed_json == [["subtitles", "prime_video"]]
    assert authed.post(f"{API}/units/{uid}/confirm").status_code == 409  # now remove


def test_confirm_rejected_for_non_likely_and_missing(authed, seed):
    uid = seed("Kept", presentation=Res.SD)
    assert authed.post(f"{API}/units/{uid}/confirm").status_code == 409
    assert authed.post(f"{API}/units/9999/confirm").status_code == 404


def test_never_suggest_turns_into_keep(authed, seed):
    uid = seed("Sure", subs=["he"])
    r = authed.post(f"{API}/units/{uid}/never-suggest", json={"value": True})
    assert r.status_code == 200 and r.json()["verdict"] == "keep"
    r = authed.post(f"{API}/units/{uid}/never-suggest", json={"value": False})
    assert r.json()["verdict"] == "remove"


def test_library_carries_never_suggest_flag(authed, seed):
    uid = seed("Sure", subs=["he"])
    row = authed.get(f"{API}/library").json()[0]
    assert row["neverSuggest"] is False and row["userConfirmed"] is False
    authed.post(f"{API}/units/{uid}/never-suggest", json={"value": True})
    assert authed.get(f"{API}/library").json()[0]["neverSuggest"] is True


def test_widget_counts_remove_only(authed, seed):
    seed("A", size=100, subs=["he"])
    seed("B", size=200, subs=["he"])
    seed("C", size=40, subs=None, service="prime_video")
    seed("D", size=7000, presentation=Res.SD)
    assert authed.get(f"{API}/widget").json() == {
        "reclaimableBytes": 300,
        "likelyBytes": 40,
        "removeCount": 2,
        "likelyCount": 1,
        "duplicatesBytes": 0,
        "freed30dBytes": 0,
    }


def test_library_search_and_verdict_filter(authed, seed):
    seed("Alpha", subs=["he"])
    seed("Beta", presentation=Res.SD)
    assert len(authed.get(f"{API}/library").json()) == 2
    assert [r["title"] for r in authed.get(f"{API}/library?q=alp").json()] == ["Alpha"]
    assert [r["title"] for r in authed.get(f"{API}/library?verdict=keep").json()] == ["Beta"]


def test_history_paging(authed):
    with get_session() as s:
        for i in range(5):
            s.add(History(at=datetime(2026, 1, i + 1), title_name=f"T{i}", size_bytes=i))
        s.commit()
    body = authed.get(f"{API}/history?page=2&pageSize=2").json()
    assert body["total"] == 5 and body["page"] == 2 and body["pageSize"] == 2
    assert [i["titleName"] for i in body["items"]] == ["T2", "T1"]


def test_connection_secret_masked_and_preserved(authed):
    r = authed.put(
        f"{API}/settings/connections/radarr", json={"url": "http://r:7878", "apiKey": "abc123"}
    )
    assert r.status_code == 200
    got = authed.get(f"{API}/settings/connections/radarr").json()
    assert got["url"] == "http://r:7878" and got["apiKey"] == "********"
    authed.put(
        f"{API}/settings/connections/radarr", json={"url": "http://r2:7878", "apiKey": "********"}
    )
    with get_session() as s:
        conn = SettingsStore(s).connection("radarr")
    assert conn.api_key == "abc123" and conn.url == "http://r2:7878"
    assert authed.get(f"{API}/settings/connections/jellyfin").json()["apiKey"] is None
    assert authed.get(f"{API}/settings/connections/bogus").status_code == 404


def test_connection_test_endpoint(authed, monkeypatch):
    class Ok:
        async def test(self):
            return "v5"

    class Bad:
        async def test(self):
            raise UpstreamError("radarr", 401, "nope")

    authed.put(f"{API}/settings/connections/radarr", json={"url": "http://r", "apiKey": "k"})
    monkeypatch.setattr(deps, "make_client", lambda name, http, conn, **kw: Ok())
    assert authed.post(f"{API}/settings/connections/radarr/test").json() == {
        "ok": True,
        "message": "v5",
    }
    monkeypatch.setattr(deps, "make_client", lambda name, http, conn, **kw: Bad())
    r = authed.post(f"{API}/settings/connections/radarr/test").json()
    assert r["ok"] is False and "401" in r["message"]
    assert authed.post(f"{API}/settings/connections/sonarr/test").json()["ok"] is False  # unset


def test_services_get_put(authed):
    rows = authed.get(f"{API}/settings/services").json()
    assert len(rows) == 7 and all(r["subscribed"] is False for r in rows)
    netflix = next(r for r in rows if r["providerId"] == "netflix")
    assert netflix["uhdImpliesHdr"] is True and netflix["hebrewDefault"] == "yes"
    netflix["subscribed"] = True
    assert authed.put(f"{API}/settings/services", json=rows).status_code == 200
    again = authed.get(f"{API}/settings/services").json()
    assert next(r for r in again if r["providerId"] == "netflix")["subscribed"] is True


def test_general_settings_and_hook(authed, app):
    got = authed.get(f"{API}/settings/general").json()
    assert got == {
        "scanTime": "03:30",
        "cacheTtlDays": 7,
        "throttleRate": 1.0,
        "addExclusion": False,
        "authMethod": "forms",
        "localBypass": False,
        "allowedHosts": [],
        "subtitleRuleEnabled": False,
        "subtitleRuleDays": 30,
        "mediaPathMappings": [],
    }
    seen = []
    app.state.on_general_saved = seen.append
    got["scanTime"] = "04:30"
    got["localBypass"] = True
    got["allowedHosts"] = [" Sweeparr.LAN ", "", "nas.local"]
    got["mediaPathMappings"] = [
        {"jellyfinPrefix": "D:\\Media\\Movies\\", "localPrefix": "/media/movies/"},
        {"jellyfinPrefix": " ", "localPrefix": "/x"},
    ]
    assert authed.put(f"{API}/settings/general", json=got).status_code == 200
    assert authed.get(f"{API}/settings/general").json()["scanTime"] == "04:30"
    assert authed.get(f"{API}/settings/general").json()["allowedHosts"] == ["sweeparr.lan", "nas.local"]
    assert authed.get(f"{API}/settings/general").json()["mediaPathMappings"] == [
        {"jellyfinPrefix": "D:/Media/Movies", "localPrefix": "/media/movies"}
    ]
    assert len(seen) == 1 and seen[0].scan_time == "04:30"
    got["scanTime"] = "25:99"
    assert authed.put(f"{API}/settings/general", json=got).status_code == 422


def test_api_key_endpoints(authed):
    key = authed.get(f"{API}/settings/general/apikey").json()["apiKey"]
    new = authed.post(f"{API}/settings/general/apikey/regenerate").json()["apiKey"]
    assert new != key and len(new) == 32
    assert authed.get(f"{API}/settings/general/apikey").json()["apiKey"] == new


def test_scan_endpoint_returns_202(authed, app, monkeypatch):
    gate = asyncio.Event()

    async def fake_scan(sf, clients):
        await gate.wait()
        return scan.ScanResult(titles=3, units=4)

    monkeypatch.setattr(deps, "build_clients", lambda store, http: Clients(None, None))
    monkeypatch.setattr(system, "run_scan", fake_scan)
    r = authed.post(f"{API}/system/tasks/scan")
    assert r.status_code == 202 and r.json() == {"started": True}
    r2 = authed.post(f"{API}/system/tasks/scan")
    assert r2.status_code == 202 and r2.json() == {"alreadyRunning": True}
    task = authed.get(f"{API}/system/tasks").json()[0]
    assert task["name"] == "Scan library" and task["running"] is True
    app.state.scan_task.get_loop().call_soon_threadsafe(gate.set)
    for _ in range(100):
        task = authed.get(f"{API}/system/tasks").json()[0]
        if not task["running"]:
            break
        time.sleep(0.05)
    assert task["running"] is False and task["lastRun"] and "3 titles" in task["lastResult"]


def test_scan_requires_jellyfin_configured(authed):
    r = authed.post(f"{API}/system/tasks/scan")
    assert r.status_code == 409 and r.json()["detail"] == "Jellyfin not configured"


class _Jf:
    async def refresh(self):
        pass


def _delete_clients(uid, calls):
    class FakeJW:
        async def find(self, kind, *, tmdb_id=None, imdb_id=None, title, year):
            return JWTitle("tm1", kind, title, year, tmdb_id, imdb_id)

        async def offers(self, jw, *, fresh=False):
            with get_session() as s:
                return [offer_from_json(o) for o in s.get(Unit, uid).offers_json]

    class FakeRadarr:
        async def delete_files_and_unmonitor(self, movie_id, *, add_exclusion):
            calls.append((movie_id, add_exclusion))
            return ["Radarr: deleted 1 file(s)"]

    return Clients(jellyfin=_Jf(), justwatch=FakeJW(), radarr=FakeRadarr())


def test_delete_endpoint(authed, seed, monkeypatch):
    uid = seed("Gone", size=123, subs=["he"])
    calls = []
    clients = _delete_clients(uid, calls)
    monkeypatch.setattr(deps, "build_clients", lambda store, http: clients)
    r = authed.post(f"{API}/delete", json={"unitIds": [uid], "wholeSeries": []})
    assert r.status_code == 200
    out = r.json()
    assert out == [
        {
            "unitId": uid,
            "titleId": out[0]["titleId"],
            "status": "deleted",
            "message": "deleted",
            "freedBytes": 123,
        }
    ]
    assert calls == [(1, False)]  # addExclusion omitted -> settings default (False)
    with get_session() as s:
        assert s.get(Unit, uid) is None and s.query(History).count() == 1


def test_delete_add_exclusion_explicit(authed, seed, monkeypatch):
    uid = seed("Gone2", subs=["he"])
    calls = []
    clients = _delete_clients(uid, calls)
    monkeypatch.setattr(deps, "build_clients", lambda store, http: clients)
    body = {"unitIds": [uid], "wholeSeries": [], "addExclusion": True}
    assert authed.post(f"{API}/delete", json=body).status_code == 200
    assert calls == [(1, True)]


def test_delete_requires_jellyfin(authed, seed):
    uid = seed("X", subs=["he"])
    r = authed.post(f"{API}/delete", json={"unitIds": [uid], "wholeSeries": []})
    assert r.status_code == 409


def test_build_clients_requires_jellyfin(client):
    from fastapi import HTTPException

    with get_session() as s:
        with pytest.raises(HTTPException) as e:
            deps.build_clients(SettingsStore(s), httpx.AsyncClient())
    assert e.value.status_code == 409


def _add_offer(uid, service, presentation=Res.HD, monetization="FLATRATE", url="http://x"):
    from sweeparr.domain import Offer, offer_to_json

    with get_session() as s:
        u = s.get(Unit, uid)
        u.offers_json = [*u.offers_json, offer_to_json(Offer(service, monetization, presentation, None, None, url, None))]
        s.commit()


def test_badges_only_for_shown_services(authed, seed):
    uid = seed("Movie", subs=["he"])  # netflix offer (badge shown by default)
    _add_offer(uid, "prime_video")  # badge hidden by default
    row = authed.get(f"{API}/library").json()[0]
    assert row["badges"] == [{"service": "Netflix", "presentation": "HD", "url": "http://nf/x"}]


def test_badges_ignore_subscription_and_pick_best(authed, seed):
    uid = seed("Movie", subs=["he"])
    with get_session() as s:
        for svc in s.scalars(select(Service)):
            svc.subscribed = False
        s.commit()
    _add_offer(uid, "netflix", Res.UHD, url="http://nf/4k")
    _add_offer(uid, "disney_plus", None, monetization="RENT")  # not flatrate
    _add_offer(uid, "disney_plus", None, url="http://d/x")
    badges = authed.get(f"{API}/library").json()[0]["badges"]
    assert badges == [
        {"service": "Disney+", "presentation": None, "url": "http://d/x"},
        {"service": "Netflix", "presentation": "UHD", "url": "http://nf/4k"},
    ]


def test_services_put_show_badge(authed):
    rows = authed.get(f"{API}/settings/services").json()
    by = {r["providerId"]: r["showBadge"] for r in rows}
    assert by["netflix"] is True and by["prime_video"] is False
    for r in rows:
        if r["providerId"] == "prime_video":
            r["showBadge"] = True
    assert authed.put(f"{API}/settings/services", json=rows).status_code == 200
    again = authed.get(f"{API}/settings/services").json()
    assert next(r for r in again if r["providerId"] == "prime_video")["showBadge"] is True
