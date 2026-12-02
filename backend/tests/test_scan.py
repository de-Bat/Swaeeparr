import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from sweeparr.clients.jellyfin import JfTitle
from sweeparr.clients.radarr import RadarrMovie
from sweeparr.clients.justwatch import JWTitle
from sweeparr.domain import (
    Check,
    CopyInfo,
    Confidence,
    LocalMedia,
    Offer,
    Res,
    check_from_json,
    check_to_json,
    local_from_json,
    local_to_json,
    offer_from_json,
    offer_to_json,
)
from sweeparr.http import UpstreamError
from sweeparr.models import Base, Copy, Service, Title, Unit
from sweeparr.scan import Clients, run_scan
from sweeparr.settings_store import seed_services


def _radarr_movie(i, over):
    base = {"id": i, "added": None, "original_language": None, "file_path": None}
    return RadarrMovie(**{**base, **over})


def media(res=Res.HD, hdr=False, subs=None):
    return LocalMedia(res=res, hdr=hdr, size_bytes=1000, local_hebrew_subs=subs)


def jf_movie(jid="m1", tmdb=100, name="Movie", original=None, local=None):
    return JfTitle(jid, "movie", name, original, 2020, tmdb, None, None, "http://p", False,
                   units=[(None, local or media())])


def jf_series(jid="s1", tvdb=500, seasons=(1, 2)):
    return JfTitle(jid, "series", "Show", None, 2019, 7, tvdb, None, "http://p", True,
                   units=[(n, media()) for n in seasons])


def nf(presentation=Res.HD, subs=("he",), seasons=None, sid="netflix"):
    return Offer(sid, "FLATRATE", presentation, None, None if subs is None else list(subs), None, seasons)


class FakeJellyfin:
    def __init__(self, titles, gate=None):
        self.titles, self.gate = titles, gate

    async def library(self):
        if self.gate is not None:
            await self.gate.wait()
        return self.titles


class FakeJW:
    def __init__(self, offers=None, match=True, error=None):
        self._offers = offers if offers is not None else [nf()]
        self.match, self.error = match, error
        self.find_calls = []

    async def providers(self):
        return [(8, "Netflix"), (119, "Amazon Prime Video")]

    async def find(self, kind, *, tmdb_id=None, imdb_id=None, title, year):
        self.find_calls.append((kind, title))
        if self.error:
            raise self.error
        return JWTitle("tm1", kind, title, year, tmdb_id, imdb_id) if self.match else None

    async def offers(self, jw, *, fresh=False):
        return self._offers


class FakeTmdb:
    def __init__(self, offers):
        self._offers = offers

    async def providers(self):
        return [(8, "Netflix")]

    async def offers(self, kind, tmdb_id):
        return self._offers


class FakeRadarr:
    def __init__(self, m, extra=None):
        """m: tmdb -> radarr id; extra: tmdb -> dict of RadarrMovie overrides."""
        self.m, self.extra = m, extra or {}

    async def movies_info(self):
        return {t: _radarr_movie(i, self.extra.get(t, {})) for t, i in self.m.items()}


class FakeSonarr:
    def __init__(self, m):
        self.m = m

    async def series_by_tvdb(self):
        return self.m


class FakeBazarr:
    def __init__(self, result):
        self.result, self.calls = result, []

    async def has_subs(self, kind, arr_id, lang="he"):
        self.calls.append((kind, arr_id))
        return self.result


@pytest.fixture
def sf(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        seed_services(s)
        for svc in s.scalars(select(Service)):
            if svc.provider_id in ("netflix", "prime_video"):
                svc.subscribed = True
        s.commit()
    yield factory
    engine.dispose()


def clients(titles, jw=None, **kw):
    kw.setdefault("radarr", FakeRadarr({100: 11, 101: 12, 102: 13, 103: 14}))
    kw.setdefault("sonarr", FakeSonarr({500: 21}))
    return Clients(jellyfin=FakeJellyfin(titles), justwatch=jw or FakeJW(), **kw)


def units(sf):
    with sf() as s:
        return list(s.scalars(select(Unit).order_by(Unit.id)))


async def test_scan_creates_units_with_verdicts(sf):
    c = clients([jf_movie(), jf_series()], FakeJW([nf(seasons={1, 2})]))
    res = await run_scan(sf, c)
    assert (res.titles, res.units, res.refreshed, res.failed, res.error) == (2, 3, 2, 0, None)
    us = units(sf)
    assert [u.verdict for u in us] == ["remove"] * 3
    assert [u.season for u in us] == [None, 1, 2]  # series units always carry their season number
    assert us[0].evaluated_at is not None and us[0].evaluated_at.tzinfo is None
    assert us[0].offers_json[0]["service_id"] == "netflix"
    assert {x["name"] for x in us[0].checks_json} >= {"availability", "managed"}
    with sf() as s:
        assert s.get(Service, "netflix").jw_provider_id == 8
        assert s.get(Service, "netflix").tmdb_provider_id is None
        m = s.scalars(select(Title).where(Title.kind == "movie")).one()
        assert m.radarr_id == 11


async def test_title_passed_to_justwatch_is_original_title(sf):
    jw = FakeJW()
    await run_scan(sf, clients([jf_movie(name="שם", original="Orig")], jw))
    assert jw.find_calls == [("movie", "Orig")]


async def test_unmanaged_title_is_keep(sf):
    c = clients([jf_movie(), jf_series()], radarr=FakeRadarr({}), sonarr=None)
    await run_scan(sf, c)
    assert {u.verdict for u in units(sf)} == {"keep"}
    assert "not managed" in units(sf)[0].reason


async def test_upstream_error_keeps_previous_evaluation(sf):
    await run_scan(sf, clients([jf_movie()]))
    before = units(sf)[0]
    assert before.verdict == "remove"
    stamp = before.evaluated_at
    res = await run_scan(sf, clients([jf_movie()], FakeJW(error=UpstreamError("justwatch", 503, "x"))))
    assert res.failed == 1
    after = units(sf)[0]
    assert (after.verdict, after.evaluated_at) == ("remove", stamp)


async def test_mass_failure_stops_with_error(sf):
    titles = [jf_movie(f"m{i}", tmdb=100 + i) for i in range(4)]
    jw = FakeJW(error=UpstreamError("justwatch", 503, "x"))
    res = await run_scan(sf, clients(titles, jw))
    assert res.error is not None
    assert res.failed == 2 and len(jw.find_calls) == 2  # stopped as soon as 50% failed


async def test_partial_failure_continues_without_error(sf):
    titles = [jf_movie(f"m{i}", tmdb=100 + i) for i in range(4)]

    class Flaky(FakeJW):
        async def find(self, kind, **kw):
            if kw["tmdb_id"] == 100:
                raise UpstreamError("justwatch", 503, "x")
            return await super().find(kind, **kw)

    res = await run_scan(sf, clients(titles, Flaky()))
    assert (res.failed, res.refreshed, res.error) == (1, 3, None)


def likely_clients():
    # Prime Video: Hebrew subs only "usually" -> ASSUMED subtitles -> LIKELY
    return clients([jf_movie()], FakeJW([nf(sid="prime_video", subs=None)]))


async def test_user_confirmed_survives_rescan(sf):
    await run_scan(sf, likely_clients())
    assert units(sf)[0].verdict == "likely_remove"
    with sf() as s:
        u = s.scalars(select(Unit)).one()
        u.user_confirmed, u.confirmed_assumed_json = True, [["subtitles", "prime_video"]]
        s.commit()
    await run_scan(sf, likely_clients())
    u = units(sf)[0]
    assert (u.verdict, u.user_confirmed, u.confirmed_assumed_json) == ("remove", True, [["subtitles", "prime_video"]])


async def test_confirmation_cleared_when_assumption_changes(sf):
    await run_scan(sf, likely_clients())
    with sf() as s:
        u = s.scalars(select(Unit)).one()
        u.user_confirmed, u.confirmed_assumed_json = True, [["hdr", "prime_video"]]  # basis differs from current
        s.commit()
    await run_scan(sf, likely_clients())
    u = units(sf)[0]
    assert (u.verdict, u.user_confirmed, u.confirmed_assumed_json) == ("likely_remove", False, None)


async def test_confirmation_kept_when_basis_identical(sf):
    await run_scan(sf, likely_clients())
    with sf() as s:
        u = s.scalars(select(Unit)).one()
        u.user_confirmed = True
        u.confirmed_assumed_json = [["subtitles", "prime_video"]]
        s.commit()
    await run_scan(sf, likely_clients())
    assert (units(sf)[0].verdict, units(sf)[0].user_confirmed) == ("remove", True)


async def test_confirmation_cleared_when_service_changes_same_check(sf):
    await run_scan(sf, likely_clients())
    with sf() as s:
        u = s.scalars(select(Unit)).one()
        u.user_confirmed = True
        u.confirmed_assumed_json = [["subtitles", "prime_video"]]
        for svc in s.scalars(select(Service)):
            if svc.provider_id == "hbo_max":
                svc.subscribed = True
            if svc.provider_id == "prime_video":
                svc.subscribed = False
        s.commit()
    c = clients([jf_movie()], FakeJW([nf(sid="hbo_max", subs=None)]))
    await run_scan(sf, c)
    u = units(sf)[0]
    assert (u.verdict, u.user_confirmed, u.confirmed_assumed_json) == ("likely_remove", False, None)


async def test_old_flat_basis_format_never_matches(sf):
    await run_scan(sf, likely_clients())
    with sf() as s:
        u = s.scalars(select(Unit)).one()
        u.user_confirmed, u.confirmed_assumed_json = True, ["subtitles"]
        s.commit()
    await run_scan(sf, likely_clients())
    assert (units(sf)[0].verdict, units(sf)[0].user_confirmed) == ("likely_remove", False)


async def test_never_suggest_respected(sf):
    await run_scan(sf, clients([jf_movie()]))
    with sf() as s:
        s.scalars(select(Unit)).one().never_suggest = True
        s.commit()
    await run_scan(sf, clients([jf_movie()]))
    assert units(sf)[0].verdict == "keep"


async def test_removed_from_jellyfin_deletes_rows(sf):
    await run_scan(sf, clients([jf_movie("m1"), jf_series("s1")]))
    await run_scan(sf, clients([jf_movie("m1")]))
    with sf() as s:
        assert [t.jellyfin_id for t in s.scalars(select(Title))] == ["m1"]
        assert [u.season for u in s.scalars(select(Unit))] == [None]


async def test_vanished_season_unit_deleted(sf):
    await run_scan(sf, clients([jf_series(seasons=(1, 2))]))
    await run_scan(sf, clients([jf_series(seasons=(1,))]))
    assert [u.season for u in units(sf)] == [1]


async def test_tmdb_fallback_gives_keep_unknown_quality(sf):
    tmdb_offer = Offer("netflix", "FLATRATE", None, None, None, None, None)
    c = clients([jf_movie()], FakeJW(match=False), tmdb=FakeTmdb([tmdb_offer]))
    await run_scan(sf, c)
    u = units(sf)[0]
    assert u.verdict == "keep"
    q = [x for x in u.checks_json if x["name"] == "quality"][0]
    assert q["confidence"] == "unknown"


async def test_no_match_without_tmdb_is_not_candidate(sf):
    await run_scan(sf, clients([jf_movie()], FakeJW(match=False)))
    assert units(sf)[0].verdict == "not_candidate"


async def test_bazarr_fills_local_subs_only_for_display(sf):
    bz = FakeBazarr(True)
    await run_scan(sf, clients([jf_movie()], bazarr=bz))
    u = units(sf)[0]
    assert u.local_json["local_hebrew_subs"] is True
    assert u.verdict == "remove"
    assert bz.calls == [("movie", 11)]


async def test_bazarr_skipped_when_jellyfin_has_subs(sf):
    bz = FakeBazarr(False)
    await run_scan(sf, clients([jf_movie(local=media(subs=True))], bazarr=bz))
    assert bz.calls == [] and units(sf)[0].local_json["local_hebrew_subs"] is True


async def test_jellyfin_failure_returns_error_and_keeps_data(sf):
    await run_scan(sf, clients([jf_movie()]))

    class Down:
        async def library(self):
            raise UpstreamError("jellyfin", 500, "boom")

    res = await run_scan(sf, Clients(jellyfin=Down(), justwatch=FakeJW()))
    assert res.error and len(units(sf)) == 1


async def test_concurrent_scan_rejected(sf):
    gate = asyncio.Event()
    c = clients([jf_movie()])
    c.jellyfin.gate = gate
    first = asyncio.create_task(run_scan(sf, c))
    await asyncio.sleep(0)
    second = await run_scan(sf, c)
    assert second.error == "scan already running"
    gate.set()
    assert (await first).error is None


def test_json_round_trips():
    o = Offer("netflix", "FLATRATE", Res.UHD, True, ["he", "en"], "http://x", {2, 1})
    assert offer_from_json(offer_to_json(o)) == o
    assert offer_to_json(o)["seasons"] == [1, 2] and offer_to_json(o)["presentation"] == 2
    o2 = Offer("hot", "FLATRATE", None, None, None, None, None)
    assert offer_from_json(offer_to_json(o2)) == o2
    m = LocalMedia(Res.HD, True, 5, None)
    assert local_from_json(local_to_json(m)) == m
    c = Check("hdr", Confidence.ASSUMED, "r")
    assert check_from_json(check_to_json(c)) == c


# ---- subtitle rule, rules_json, copies -------------------------------------------------------

NOW = datetime.now(UTC).replace(tzinfo=None)


def sub_clients(titles, *, days_old=40, subs=False, original=None, jw=None, enabled=True, **kw):
    local = media(subs=subs)
    local.audio_langs = ["eng"]
    for t in titles:
        t.units = [(None, local)]
    radarr = FakeRadarr(
        {100: 11}, {100: {"added": NOW - timedelta(days=days_old), "original_language": original}}
    )
    c = clients(titles, jw or FakeJW(offers=[]), radarr=radarr, **kw)
    c.subtitle_rule = (enabled, 30)
    return c


async def test_subtitle_rule_marks_old_movie_remove(sf):
    await run_scan(sf, sub_clients([jf_movie()]))
    u = units(sf)[0]
    assert u.verdict == "remove"
    assert u.rules_json == ["subtitles"]


async def test_subtitle_rule_disabled_by_default(sf):
    c = sub_clients([jf_movie()], enabled=False)
    await run_scan(sf, c)
    u = units(sf)[0]
    assert u.verdict != "remove" or u.rules_json == ["streaming"]
    assert "subtitles" not in u.rules_json
    assert Clients(jellyfin=None, justwatch=None).subtitle_rule == (False, 30)


async def test_both_rules_recorded(sf):
    await run_scan(sf, sub_clients([jf_movie()], jw=FakeJW([nf(subs=("he",))])))
    u = units(sf)[0]
    assert u.verdict == "remove"
    assert u.rules_json == ["streaming", "subtitles"]


async def test_date_created_fallback_for_age(sf):
    t = jf_movie()
    t.date_created = (NOW - timedelta(days=40)).replace(tzinfo=UTC)
    c = sub_clients([t])
    c.radarr = FakeRadarr({100: 11})  # no Radarr added date
    await run_scan(sf, c)
    assert units(sf)[0].rules_json == ["subtitles"]


def _copy(item_id, path, **kw):
    return CopyInfo(item_id, path, kw.get("res", Res.UHD), False, False, kw.get("size", 5))


async def test_copies_written_and_tracked_by_path_suffix(sf):
    t = jf_movie()
    t.copies = [
        _copy("a", r"D:\media\movies\Dune (2021)\Dune.2160p.mkv"),
        _copy("b", r"D:\media\movies\Dune (2021)\Dune.1080p.mkv"),
    ]
    c = sub_clients([t], enabled=False)
    c.radarr = FakeRadarr({100: 11}, {100: {"file_path": "/movies/Dune (2021)/Dune.2160p.mkv"}})
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
    assert rows["a"].tracked is True and rows["b"].tracked is False
    assert rows["a"].keep is True


async def test_keep_by_user_survives_rescan(sf):
    t = jf_movie()
    t.copies = [_copy("a", "/m/Dune/a.mkv"), _copy("b", "/m/Dune/b.mkv")]
    c = sub_clients([t], enabled=False)
    c.radarr = FakeRadarr({100: 11}, {100: {"file_path": "/x/Dune/a.mkv"}})
    await run_scan(sf, c)
    with sf() as s:
        b = s.scalars(select(Copy).where(Copy.jellyfin_item_id == "b")).one()
        b.keep, b.keep_by_user = True, True
        a = s.scalars(select(Copy).where(Copy.jellyfin_item_id == "a")).one()
        a.keep, a.keep_by_user = False, True
        s.commit()
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
    assert len(rows) == 2
    assert (rows["a"].keep, rows["a"].keep_by_user) == (False, True)
    assert (rows["b"].keep, rows["b"].keep_by_user) == (True, True)


async def test_vanished_user_keep_reruns_suggest_keep(sf):
    t = jf_movie()
    t.copies = [_copy("a", "/m/Dune/a.mkv"), _copy("b", "/m/Dune/b.mkv", size=9)]
    c = sub_clients([t], enabled=False)
    c.radarr = FakeRadarr({100: 11}, {100: {"file_path": "/x/Dune/a.mkv"}})
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
        rows["b"].keep, rows["b"].keep_by_user = True, True
        rows["a"].keep, rows["a"].keep_by_user = False, True
        s.commit()
    t.copies = [_copy("a", "/m/Dune/a.mkv"), _copy("c", "/m/Dune/c.mkv", size=7)]  # b vanished
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
    assert [k for k, r in rows.items() if r.keep] == ["c"]  # largest wins; exactly one kept
    assert not any(r.keep_by_user for r in rows.values())


async def test_new_copy_does_not_steal_user_keep(sf):
    t = jf_movie()
    t.copies = [_copy("a", "/m/Dune/a.mkv"), _copy("b", "/m/Dune/b.mkv")]
    c = sub_clients([t], enabled=False)
    c.radarr = FakeRadarr({100: 11}, {100: {"file_path": "/x/Dune/a.mkv"}})
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
        rows["b"].keep, rows["b"].keep_by_user = True, True
        rows["a"].keep, rows["a"].keep_by_user = False, True
        s.commit()
    t.copies.append(_copy("c", "/m/Dune/c.mkv", size=99))
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
    assert [k for k, r in rows.items() if r.keep] == ["b"]


async def test_subtitle_rule_skips_never_suggest(sf):
    c = sub_clients([jf_movie()])
    await run_scan(sf, c)
    with sf() as s:
        s.scalars(select(Unit)).one().never_suggest = True
        s.commit()
    await run_scan(sf, c)
    u = units(sf)[0]
    assert u.verdict != "remove"
    assert u.rules_json == []


async def test_subtitle_rule_skips_unmanaged(sf):
    c = sub_clients([jf_movie()])
    c.radarr = FakeRadarr({})
    await run_scan(sf, c)
    u = units(sf)[0]
    assert u.verdict != "remove"
    assert u.rules_json == []


def _no_streams_movie():
    """A Jellyfin movie whose MediaSources carry no stream data (C1)."""
    from sweeparr.clients.jellyfin import _item_media

    t = jf_movie()
    t.units = [(None, _item_media({"MediaSources": [{"Size": 1000, "MediaStreams": []}]}))]
    return t


@pytest.mark.parametrize("bazarr", [None, False])
async def test_subtitle_rule_keeps_movie_without_stream_data(sf, bazarr):
    radarr = FakeRadarr(
        {100: 11}, {100: {"added": NOW - timedelta(days=90), "original_language": "english"}}
    )
    kw = {} if bazarr is None else {"bazarr": FakeBazarr(bazarr)}
    c = clients([_no_streams_movie()], FakeJW(offers=[]), radarr=radarr, **kw)
    c.subtitle_rule = (True, 30)
    await run_scan(sf, c)
    u = units(sf)[0]
    assert u.verdict != "remove" and u.rules_json == []
    assert u.local_json["local_hebrew_subs"] is None


async def test_removed_title_deletes_its_copies(sf):
    t = jf_movie()
    t.copies = [_copy("a", "/m/a.mkv"), _copy("b", "/m/b.mkv")]
    await run_scan(sf, clients([t, jf_movie("m2", tmdb=101)]))
    await run_scan(sf, clients([jf_movie("m2", tmdb=101)]))
    with sf() as s:
        assert s.scalars(select(Copy)).all() == []


async def test_separate_jellyfin_items_same_tmdb_form_one_group(sf):
    """I8: a second Jellyfin item for the same TMDB id joins the movie's duplicate group."""
    from sweeparr.duplicates import copy_groups

    a, b = jf_movie("m1"), jf_movie("m2", name="Movie (extra)")
    a.copies = [_copy("a", "/m/Movie/Movie.2160p.mkv", size=50)]
    b.copies = [_copy("b", "/m/Movie/Movie.extra.mkv", res=Res.HD, size=80)]
    c = sub_clients([a, b], enabled=False)
    c.radarr = FakeRadarr({100: 11}, {100: {"file_path": "/x/Movie/Movie.2160p.mkv"}})
    await run_scan(sf, c)
    with sf() as s:
        (group,) = copy_groups(s).values()
        rows = {r.jellyfin_item_id: r for r in group}
    assert set(rows) == {"a", "b"}
    assert rows["a"].tracked and not rows["b"].tracked
    assert [k for k, r in rows.items() if r.keep] == ["a"]  # exactly one kept across both items


async def test_user_keep_in_other_item_survives_rescan(sf):
    a, b = jf_movie("m1"), jf_movie("m2")
    a.copies = [_copy("a", "/m/Movie/a.mkv")]
    b.copies = [_copy("b", "/m/Movie/b.mkv", res=Res.HD)]
    c = sub_clients([a, b], enabled=False)
    await run_scan(sf, c)
    with sf() as s:
        for r in s.scalars(select(Copy)):
            r.keep, r.keep_by_user = r.jellyfin_item_id == "b", True
        s.commit()
    await run_scan(sf, c)
    with sf() as s:
        rows = {r.jellyfin_item_id: r for r in s.scalars(select(Copy))}
    assert (rows["a"].keep, rows["b"].keep) == (False, True)
