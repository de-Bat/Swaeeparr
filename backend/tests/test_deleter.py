import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from sweeparr import scan
from sweeparr.clients._base import PartialDeleteError
from sweeparr.clients.jellyfin import JfTitle
from sweeparr.clients.justwatch import JWTitle
from sweeparr.clients.radarr import RadarrMovie
from sweeparr.deleter import DeleteOutcome, DeleteRequest, delete_items
from sweeparr.domain import LocalMedia, Offer, Res, local_to_json
from sweeparr.http import UpstreamError
from sweeparr.models import Base, Copy, History, Service, Title, Unit
from sweeparr.scan import Clients
from sweeparr.settings_store import seed_services


def nf(presentation=Res.HD, subs=("he",), seasons=None, sid="netflix"):
    return Offer(sid, "FLATRATE", presentation, None, None if subs is None else list(subs), None, seasons)


class FakeJellyfin:
    def __init__(self, error=None, item=None, item_error=None):
        self.error, self.refreshes = error, 0
        self.item, self.item_error = item, item_error

    async def movie_item(self, jellyfin_id):
        if self.item_error:
            raise self.item_error
        return self.item

    async def refresh(self):
        self.refreshes += 1
        if self.error:
            raise self.error


class FakeJW:
    def __init__(self, offers=None, match=True, error=None):
        self._offers = offers if offers is not None else [nf()]
        self.match, self.error = match, error
        self.find_calls, self.fresh_calls = [], []

    async def find(self, kind, *, tmdb_id=None, imdb_id=None, title, year):
        self.find_calls.append(title)
        if self.error:
            raise self.error
        return JWTitle("tm1", kind, title, year, tmdb_id, imdb_id) if self.match else None

    async def offers(self, jw, *, fresh=False):
        self.fresh_calls.append(fresh)
        return self._offers


class FakeRadarr:
    def __init__(self, fail=None):
        self.fail, self.calls = fail or {}, []

    async def movies_info(self):
        return {100: RadarrMovie(11, NOW - timedelta(days=40), None, None)}

    async def delete_files_and_unmonitor(self, movie_id, *, add_exclusion):
        self.calls.append((movie_id, add_exclusion))
        if movie_id in self.fail:
            raise self.fail[movie_id]
        return ["Radarr: unmonitored", "Radarr: deleted 1 file(s)"]


class FakeSonarr:
    def __init__(self, fail=None):
        self.fail, self.seasons, self.series = fail, [], []
        self.files = {1, 2}

    async def seasons_with_files(self, series_id):
        return set(self.files)

    async def delete_season(self, series_id, season):
        self.seasons.append((series_id, season))
        if self.fail:
            raise self.fail
        return [f"Sonarr: unmonitored season {season}"]

    async def delete_series(self, series_id, *, add_exclusion):
        self.series.append((series_id, add_exclusion))
        if self.fail:
            raise self.fail
        return ["Sonarr: unmonitored series"]


class FakeSeerr:
    def __init__(self, result=True, error=None):
        self.result, self.error, self.calls = result, error, []

    async def clear_request(self, kind, tmdb_id):
        self.calls.append((kind, tmdb_id))
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def sf(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        seed_services(s)
        s.get(Service, "netflix").subscribed = True
        s.commit()
    yield factory
    engine.dispose()


def add_movie(sf, tmdb=100, radarr_id=11, verdict="remove", size=1000):
    with sf() as s:
        t = Title(kind="movie", name=f"Movie{tmdb}", year=2020, tmdb_id=tmdb, radarr_id=radarr_id)
        s.add(t)
        s.flush()
        u = Unit(title_id=t.id, season=None, size_bytes=size, verdict=verdict,
                 local_json=local_to_json(LocalMedia(Res.HD, False, size, None)))
        s.add(u)
        s.commit()
        return t.id, u.id


def add_series(sf, seasons=((1, "remove"), (2, "remove")), ended=True, sonarr_id=21, tmdb=7):
    with sf() as s:
        t = Title(kind="series", name="Show", year=2019, tmdb_id=tmdb, sonarr_id=sonarr_id, ended=ended)
        s.add(t)
        s.flush()
        ids = []
        for n, verdict in seasons:
            u = Unit(title_id=t.id, season=n, size_bytes=500, verdict=verdict,
                     local_json=local_to_json(LocalMedia(Res.HD, False, 500, None)))
            s.add(u)
            s.flush()
            ids.append(u.id)
        s.commit()
        return t.id, ids


def mk(jw=None, **kw):
    kw.setdefault("radarr", FakeRadarr())
    kw.setdefault("sonarr", FakeSonarr())
    kw.setdefault("jellyseerr", None)
    return Clients(jellyfin=kw.pop("jellyfin", FakeJellyfin()), justwatch=jw or FakeJW(), **kw)


def history(sf):
    with sf() as s:
        return list(s.scalars(select(History).order_by(History.id)))


def unit_ids(sf):
    with sf() as s:
        return [u.id for u in s.scalars(select(Unit).order_by(Unit.id))]


async def run(sf, c, units=(), series=(), exclusion=False):
    return await delete_items(sf, c, DeleteRequest(list(units), list(series)), add_exclusion=exclusion)


async def test_deletes_remove_unit_and_writes_history(sf):
    tid, uid = add_movie(sf)
    jw, radarr = FakeJW(), FakeRadarr()
    out = await run(sf, mk(jw, radarr=radarr), [uid], exclusion=True)
    assert out == [DeleteOutcome(uid, tid, "deleted", "deleted", 1000)]
    assert radarr.calls == [(11, True)]
    assert jw.fresh_calls == [True]
    assert unit_ids(sf) == []
    (h,) = history(sf)
    assert (h.title_name, h.season, h.size_bytes, h.service_name) == ("Movie100", None, 1000, "Netflix")
    assert h.actions_json == ["Radarr: unmonitored", "Radarr: deleted 1 file(s)"]
    assert not h.warnings_json


async def test_likely_unit_skipped(sf):
    tid, uid = add_movie(sf, verdict="likely_remove")
    radarr = FakeRadarr()
    (o,) = await run(sf, mk(radarr=radarr), [uid])
    assert (o.status, o.message, o.freed_bytes) == ("skipped", "not approved", 0)
    assert radarr.calls == [] and unit_ids(sf) == [uid] and history(sf) == []


async def test_recheck_offer_gone_skips(sf):
    tid, uid = add_movie(sf)
    radarr = FakeRadarr()
    (o,) = await run(sf, mk(FakeJW(offers=[]), radarr=radarr), [uid])
    assert o.status == "skipped" and "Not available on a subscribed service" in o.message
    assert radarr.calls == [] and unit_ids(sf) == [uid] and history(sf) == []


async def test_recheck_upstream_error_skips_without_deleting(sf):
    tid, uid = add_movie(sf)
    radarr = FakeRadarr()
    jw = FakeJW(error=UpstreamError("justwatch", 503, "down"))
    (o,) = await run(sf, mk(jw, radarr=radarr), [uid])
    assert o.status == "skipped" and o.message.startswith("could not re-check: ")
    assert radarr.calls == [] and unit_ids(sf) == [uid] and history(sf) == []


async def test_jellyseerr_failure_is_warning(sf):
    tid, uid = add_movie(sf)
    seerr = FakeSeerr(error=UpstreamError("jellyseerr", 500, "boom"))
    (o,) = await run(sf, mk(jellyseerr=seerr), [uid])
    assert o.status == "deleted" and "jellyseerr" in o.message.lower()
    assert seerr.calls == [("movie", 100)]
    (h,) = history(sf)
    assert h.warnings_json and unit_ids(sf) == []


async def test_jellyseerr_false_is_not_a_warning(sf):
    tid, uid = add_movie(sf)
    (o,) = await run(sf, mk(jellyseerr=FakeSeerr(result=False)), [uid])
    assert o.status == "deleted" and o.message == "deleted"
    assert not history(sf)[0].warnings_json


async def test_radarr_failure_continues_batch(sf):
    t1, u1 = add_movie(sf, tmdb=100, radarr_id=11)
    t2, u2 = add_movie(sf, tmdb=101, radarr_id=12)
    radarr = FakeRadarr(fail={11: UpstreamError("radarr", 500, "bad")})
    outs = await run(sf, mk(radarr=radarr), [u1, u2])
    assert [o.status for o in outs] == ["failed", "deleted"]
    assert outs[0].freed_bytes == 0 and outs[1].freed_bytes == 1000
    assert unit_ids(sf) == [u1]
    assert len(history(sf)) == 1  # plain failure: no history row


async def test_partial_delete_error_records_history_and_keeps_unit(sf):
    tid, uid = add_movie(sf)
    cause = UpstreamError("radarr", 500, "exclusion failed")
    radarr = FakeRadarr(fail={11: PartialDeleteError(["Radarr: unmonitored"], cause)})
    (o,) = await run(sf, mk(radarr=radarr), [uid])
    assert o.status == "failed" and o.message.startswith("partially deleted: ") and o.freed_bytes == 0
    assert unit_ids(sf) == [uid]
    (h,) = history(sf)
    assert h.actions_json == ["Radarr: unmonitored"] and h.warnings_json


async def test_whole_series_requires_ended_and_all_remove(sf):
    sonarr = FakeSonarr()
    jw = FakeJW([nf(seasons={1, 2})])
    t1, ids1 = add_series(sf, ended=False)
    (o,) = await run(sf, mk(jw, sonarr=sonarr), series=[t1])
    assert (o.unit_id, o.title_id, o.status) == (None, t1, "skipped") and "ended" in o.message
    t2, ids2 = add_series(sf, seasons=((1, "remove"), (2, "likely_remove")), sonarr_id=22, tmdb=8)
    (o,) = await run(sf, mk(jw, sonarr=sonarr), series=[t2])
    assert o.status == "skipped"
    assert sonarr.series == [] and history(sf) == [] and len(unit_ids(sf)) == 4
    t3, ids3 = add_series(sf, sonarr_id=23, tmdb=9)
    (o,) = await run(sf, mk(jw, sonarr=sonarr), series=[t3], exclusion=True)
    assert (o.unit_id, o.title_id, o.status, o.freed_bytes) == (None, t3, "deleted", 1000)
    assert sonarr.series == [(23, True)]
    (h,) = history(sf)
    assert (h.season, h.size_bytes) == (None, 1000)
    assert not set(ids3) & set(unit_ids(sf))


async def test_season_delete_uses_delete_season(sf):
    tid, ids = add_series(sf)
    sonarr = FakeSonarr()
    outs = await run(sf, mk(FakeJW([nf(seasons={1, 2})]), sonarr=sonarr), [ids[0]], exclusion=True)
    assert [o.status for o in outs] == ["deleted"]
    assert sonarr.seasons == [(21, 1)] and sonarr.series == []
    assert unit_ids(sf) == [ids[1]] and history(sf)[0].season == 1


async def test_jellyfin_refresh_called_once(sf):
    _, u1 = add_movie(sf, tmdb=100, radarr_id=11)
    _, u2 = add_movie(sf, tmdb=101, radarr_id=12)
    jf = FakeJellyfin()
    await run(sf, mk(jellyfin=jf), [u1, u2])
    assert jf.refreshes == 1


async def test_jellyfin_not_refreshed_when_nothing_deleted(sf):
    _, uid = add_movie(sf, verdict="keep")
    jf = FakeJellyfin()
    await run(sf, mk(jellyfin=jf), [uid])
    assert jf.refreshes == 0


async def test_jellyfin_refresh_failure_warns_last_deleted(sf):
    _, u1 = add_movie(sf, tmdb=100, radarr_id=11)
    _, u2 = add_movie(sf, tmdb=101, radarr_id=12)
    jf = FakeJellyfin(error=UpstreamError("jellyfin", 500, "x"))
    outs = await run(sf, mk(jellyfin=jf), [u1, u2])
    assert [o.status for o in outs] == ["deleted", "deleted"]
    assert outs[0].message == "deleted" and "jellyfin" in outs[1].message.lower()
    h1, h2 = history(sf)
    assert not h1.warnings_json and h2.warnings_json


async def test_waits_for_scan_lock(sf):
    _, uid = add_movie(sf)
    radarr = FakeRadarr()
    async with scan._scan_lock:
        task = asyncio.create_task(run(sf, mk(radarr=radarr), [uid]))
        await asyncio.sleep(0.05)
        assert radarr.calls == [] and not task.done()
    (o,) = await task
    assert o.status == "deleted"


async def test_season_delete_does_not_clear_jellyseerr_but_series_does(sf):
    tid, ids = add_series(sf)
    seerr, jw = FakeSeerr(), FakeJW([nf(seasons={1, 2})])
    await run(sf, mk(jw, jellyseerr=seerr), [ids[0]])
    assert seerr.calls == []
    sonarr = FakeSonarr()
    sonarr.files = {2}  # season 1 files are gone
    await run(sf, mk(jw, sonarr=sonarr, jellyseerr=seerr), series=[tid])
    assert seerr.calls == [("series", 7)]


async def test_jellyseerr_non_upstream_error_after_delete_still_records_history(sf):
    _, u1 = add_movie(sf, tmdb=100, radarr_id=11)
    _, u2 = add_movie(sf, tmdb=101, radarr_id=12)
    outs = await run(sf, mk(jellyseerr=FakeSeerr(error=ValueError("not json"))), [u1, u2])
    assert [o.status for o in outs] == ["deleted", "deleted"]
    h1, h2 = history(sf)
    assert h1.warnings_json and h2.warnings_json and unit_ids(sf) == []


async def test_unexpected_arr_error_fails_item_and_continues(sf):
    t1, u1 = add_movie(sf, tmdb=100, radarr_id=11)
    t2, u2 = add_movie(sf, tmdb=101, radarr_id=12)
    radarr = FakeRadarr(fail={11: KeyError("tmdbId")})
    outs = await run(sf, mk(radarr=radarr), [u1, u2])
    assert [o.status for o in outs] == ["failed", "deleted"]
    assert outs[0].message.startswith("unexpected error: KeyError")
    h1, _ = history(sf)
    assert h1.actions_json == ["Radarr: unmonitor may have been applied"] and h1.warnings_json
    assert unit_ids(sf) == [u1]


async def test_whole_series_skips_when_sonarr_has_unevaluated_season(sf):
    tid, ids = add_series(sf)
    sonarr = FakeSonarr()
    sonarr.files = {1, 2, 3}
    (o,) = await run(sf, mk(FakeJW([nf(seasons={1, 2})]), sonarr=sonarr), series=[tid])
    assert o.status == "skipped" and o.message == "season 3 not evaluated"
    assert sonarr.series == [] and len(unit_ids(sf)) == 2


async def test_recheck_non_upstream_error_skips_item_and_batch_continues(sf):
    t1, u1 = add_movie(sf, tmdb=100, radarr_id=11)
    t2, u2 = add_movie(sf, tmdb=101, radarr_id=12)

    class FlakyJW(FakeJW):
        async def find(self, kind, *, tmdb_id=None, imdb_id=None, title, year):
            if tmdb_id == 100:
                raise ValueError("bad payload")
            return await super().find(kind, tmdb_id=tmdb_id, imdb_id=imdb_id, title=title, year=year)

    radarr = FakeRadarr()
    outs = await run(sf, mk(FlakyJW(), radarr=radarr), [u1, u2])
    assert [o.status for o in outs] == ["skipped", "deleted"]
    assert outs[0].message == "could not re-check: ValueError: bad payload"
    assert radarr.calls == [(12, False)] and unit_ids(sf) == [u1]


async def test_whole_series_non_upstream_error_in_seasons_with_files_skips(sf):
    tid, ids = add_series(sf)

    class BrokenSonarr(FakeSonarr):
        async def seasons_with_files(self, series_id):
            raise KeyError("seasonNumber")

    sonarr = BrokenSonarr()
    (o,) = await run(sf, mk(FakeJW([nf(seasons={1, 2})]), sonarr=sonarr), series=[tid])
    assert o.status == "skipped" and o.message.startswith("could not re-check: KeyError")
    assert sonarr.series == [] and len(unit_ids(sf)) == 2


# ---- rule-aware re-check -----------------------------------------------------------------------

NOW = datetime.now(UTC).replace(tzinfo=None)


def jf_item(subs=False):
    local = LocalMedia(Res.HD, False, 1000, subs, ["eng"])
    return JfTitle("jf1", "movie", "Movie100", None, 2020, 100, None, None, "", False, [(None, local)])


def add_sub_movie(sf, rules=("subtitles",), never_suggest=False, radarr_id=11):
    tid, uid = add_movie(sf, radarr_id=radarr_id)
    with sf() as s:
        s.get(Title, tid).jellyfin_id = "jf1"
        u = s.get(Unit, uid)
        u.rules_json, u.never_suggest = list(rules) if rules is not None else None, never_suggest
        s.commit()
    return tid, uid


def sub_mk(item=None, enabled=True, **kw):
    c = mk(jw=FakeJW(offers=[]), jellyfin=FakeJellyfin(item=item or jf_item(), **kw))
    c.subtitle_rule = (enabled, 30)
    return c


async def test_subtitle_only_unit_deletes_after_fresh_recheck(sf):
    tid, uid = add_sub_movie(sf)
    radarr = FakeRadarr()
    c = sub_mk()
    c.radarr = radarr
    out = await run(sf, c, [uid])
    assert out == [DeleteOutcome(uid, tid, "deleted", "deleted", 1000)]
    assert radarr.calls == [(11, False)]
    (h,) = history(sf)
    assert h.service_name == "No Hebrew subtitles"


async def test_subtitle_unit_skipped_when_subs_appeared(sf):
    tid, uid = add_sub_movie(sf)
    radarr = FakeRadarr()
    c = sub_mk(item=jf_item(subs=True))
    c.radarr = radarr
    (o,) = await run(sf, c, [uid])
    assert (o.status, o.message) == ("skipped", "re-check: Hebrew subtitles present")
    assert radarr.calls == [] and unit_ids(sf) == [uid]


async def test_v1_unit_without_rules_json_uses_streaming(sf):
    tid, uid = add_sub_movie(sf, rules=None)
    c = sub_mk()
    c.justwatch = FakeJW()
    (o,) = await run(sf, c, [uid])
    assert o.status == "deleted"
    assert history(sf)[0].service_name == "Netflix"


async def test_subtitle_recheck_error_skips_not_aborts(sf):
    t1, bad = add_sub_movie(sf)
    t2, good = add_movie(sf, tmdb=200, radarr_id=12)
    c = sub_mk(item_error=UpstreamError("jellyfin", 503, "down"))
    c.justwatch = FakeJW()
    out = await run(sf, c, [bad, good])
    assert out[0].status == "skipped" and out[0].message.startswith("could not re-check:")
    assert out[1].status == "deleted"


async def test_subtitle_rule_disabled_skips(sf):
    tid, uid = add_sub_movie(sf)
    (o,) = await run(sf, sub_mk(enabled=False), [uid])
    assert (o.status, o.message) == ("skipped", "re-check: subtitle rule disabled")


async def test_subtitle_unit_never_suggest_skips(sf):
    tid, uid = add_sub_movie(sf, never_suggest=True)
    (o,) = await run(sf, sub_mk(), [uid])
    assert (o.status, o.message) == ("skipped", "re-check: never suggest")


async def test_both_rules_deletes_when_streaming_gone_but_subtitles_hold(sf):
    tid, uid = add_sub_movie(sf, rules=("streaming", "subtitles"))
    c = sub_mk()
    c.justwatch = FakeJW(offers=[])
    (o,) = await run(sf, c, [uid])
    assert o.status == "deleted"
    assert history(sf)[0].service_name == "No Hebrew subtitles"


async def test_subtitle_recheck_keeps_movie_without_stream_data(sf):
    """C1: fresh Jellyfin item with empty MediaStreams -> "Hebrew subtitles unknown", nothing deleted."""
    from sweeparr.clients.jellyfin import _item_media

    tid, uid = add_sub_movie(sf)
    local = _item_media({"MediaSources": [{"Size": 1000, "MediaStreams": []}]})
    item = JfTitle("jf1", "movie", "Movie100", None, 2020, 100, None, None, "", False, [(None, local)])

    class EnglishRadarr(FakeRadarr):
        async def movies_info(self):
            return {100: RadarrMovie(11, NOW - timedelta(days=90), "english", None)}

    radarr = EnglishRadarr()
    c = sub_mk(item=item)
    c.radarr = radarr
    (o,) = await run(sf, c, [uid])
    assert (o.status, o.message) == ("skipped", "re-check: Hebrew subtitles unknown")
    assert radarr.calls == [] and unit_ids(sf) == [uid]


async def test_remove_movie_with_untracked_copies_records_radarr_file_and_warns(sf):
    """I3: Radarr deletes only its file; History/outcome say so and the extra copies stay listed."""
    tid, uid = add_movie(sf, size=10 * 10**9)
    with sf() as s:
        s.add(Copy(title_id=tid, jellyfin_item_id="a", path="/movies/M/M.2160p.mkv",
                   size_bytes=6 * 10**9, tracked=True, keep=True))
        s.add(Copy(title_id=tid, jellyfin_item_id="b", path="/movies/M/M.1080p.mkv",
                   size_bytes=4 * 10**9, tracked=False, keep=False))
        s.commit()
    (o,) = await run(sf, mk(), [uid])
    warning = (
        "1 untracked copy remains (4.0 GB): /movies/M/M.1080p.mkv — delete them from Duplicates "
        "before removing the movie, or remove them manually"
    )
    assert (o.status, o.freed_bytes) == ("deleted", 6 * 10**9)
    assert o.message == f"deleted; warning: {warning}"
    (h,) = history(sf)
    assert h.size_bytes == 6 * 10**9 and h.warnings_json == [warning]
    with sf() as s:
        assert len(s.scalars(select(Copy)).all()) == 2  # the Duplicates group survives


async def test_remove_movie_single_copy_unchanged(sf):
    tid, uid = add_movie(sf)
    with sf() as s:
        s.add(Copy(title_id=tid, jellyfin_item_id="a", path="/m/a.mkv", size_bytes=1000,
                   tracked=True, keep=True))
        s.commit()
    (o,) = await run(sf, mk(), [uid])
    assert (o.message, o.freed_bytes) == ("deleted", 1000)
    assert not history(sf)[0].warnings_json
