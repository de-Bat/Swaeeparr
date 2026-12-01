import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from sweeparr.clients.jellyfin import JfTitle
from sweeparr.clients.radarr import RadarrMovie
from sweeparr.db import get_session
from sweeparr.deleter import DeleteOutcome, delete_copies
from sweeparr.domain import CopyInfo, Res
from sweeparr.duplicates import deletable, group_status, keep_rank, suggest_keep
from sweeparr.http import UpstreamError
from sweeparr.models import Base, Copy, History, Title
from sweeparr.scan import Clients
from sweeparr.settings_store import seed_services

API = "/api/v1"

TRACKED = "/movies/Dune (2021)/Dune.2160p.mkv"  # Radarr's file
EXTRA = "/movies/Dune (2021)/Dune.1080p.mkv"
OTHER = "/movies/Dune (2021)/Dune.720p.mkv"


def cp(res=Res.HD, hdr=False, subs=False, size=10, tracked=False, keep=False, **kw):
    return Copy(res=int(res), hdr=hdr, hebrew_subs=subs, size_bytes=size, tracked=tracked,
                keep=keep, jellyfin_item_id=kw.get("item", "x"), path=kw.get("path", "/x"))


# ---- pure logic -------------------------------------------------------------------------------


def test_suggest_keep_order():
    uhd_sdr, hd_hdr = cp(Res.UHD), cp(Res.HD, hdr=True, size=99)
    assert suggest_keep([hd_hdr, uhd_sdr]) is uhd_sdr
    hdr, sdr = cp(Res.UHD, hdr=True), cp(Res.UHD, size=99)
    assert suggest_keep([sdr, hdr]) is hdr
    subs, nosubs = cp(subs=True), cp(size=99)
    assert suggest_keep([nosubs, subs]) is subs
    big, small = cp(size=20), cp(size=10)
    assert suggest_keep([small, big]) is big
    a, b = cp(), cp(tracked=True)
    assert suggest_keep([a, b]) is b
    assert keep_rank(big) == (int(Res.HD), False, False, 20)


def test_group_status_import_first():
    tracked, extra = cp(tracked=True), cp(Res.UHD, keep=True)
    assert group_status([tracked, extra]) == "import_first"
    assert deletable(tracked, [tracked, extra]) == "managed by Radarr"
    assert deletable(extra, [tracked, extra]) == "kept copy"
    third = cp()
    assert deletable(third, [tracked, extra, third]) == "import the kept copy in Radarr first"
    tracked.keep, extra.keep = True, False
    assert group_status([tracked, extra]) == "ok"
    assert deletable(extra, [tracked, extra]) is None


def test_no_tracked_copy_nothing_deletable():
    a, b = cp(keep=True), cp()
    assert group_status([a, b]) == "no_tracked"
    assert deletable(a, [a, b]) == "kept copy"
    assert deletable(b, [a, b]) == "Radarr's copy unknown"


# ---- API --------------------------------------------------------------------------------------


def seed_group(n_copies=2, kept_tracked=True, name="Dune", size=100):
    with get_session() as s:
        t = Title(kind="movie", name=name, year=2021, poster_url="http://p", tmdb_id=100,
                  radarr_id=11, jellyfin_id="m1")
        s.add(t)
        s.flush()
        paths = [TRACKED, EXTRA, OTHER][:n_copies]
        ids = []
        for i, p in enumerate(paths):
            c = Copy(title_id=t.id, jellyfin_item_id=f"v{i}", path=p, res=2 - i, hdr=False,
                     hebrew_subs=False, size_bytes=size * (i + 1), tracked=i == 0,
                     keep=(i == 0) if kept_tracked else (i == 1))
            s.add(c)
            s.flush()
            ids.append(c.id)
        s.commit()
        return t.id, ids


def test_api_lists_only_groups(authed):
    seed_group(1, name="Single")
    small_tid, _ = seed_group(2, name="Small", size=10)
    big_tid, (k, e) = seed_group(2, name="Big", size=100)
    r = authed.get(f"{API}/duplicates")
    assert r.status_code == 200
    body = r.json()
    assert [g["title"] for g in body] == ["Big", "Small"]
    g = body[0]
    assert (g["titleId"], g["status"], g["reclaimableBytes"]) == (big_tid, "ok", 200)
    assert g["year"] == 2021 and g["posterUrl"] == "http://p" and g["badges"] == []
    copies = {c["copyId"]: c for c in g["copies"]}
    assert copies[k]["keep"] and copies[k]["tracked"] and copies[k]["reason"] == "kept copy"
    assert copies[e]["deletable"] is True and copies[e]["reason"] is None
    assert set(copies[e]) == {"copyId", "path", "res", "hdr", "hebrewSubs", "sizeBytes",
                              "tracked", "keep", "deletable", "reason"}


def test_duplicates_requires_auth(client):
    assert client.get(f"{API}/duplicates").status_code == 401


def test_keep_switch_persists(authed):
    tid, (k, e) = seed_group(2)
    r = authed.post(f"{API}/duplicates/{tid}/keep", json={"copyId": e})
    assert r.status_code == 200
    assert r.json()["status"] == "import_first"
    with get_session() as s:
        rows = {c.id: c for c in s.scalars(select(Copy))}
    assert (rows[e].keep, rows[e].keep_by_user) == (True, True)
    assert (rows[k].keep, rows[k].keep_by_user) == (False, True)
    assert authed.post(f"{API}/duplicates/{tid}/keep", json={"copyId": 999}).status_code == 404
    assert authed.post(f"{API}/duplicates/999/keep", json={"copyId": e}).status_code == 404


# ---- deleter ----------------------------------------------------------------------------------


class FakeJellyfin:
    def __init__(self, copies, can=True, delete_error=None):
        self.copies, self.can, self.delete_error = copies, can, delete_error
        self.deleted, self.refreshes = [], 0

    async def movie_item(self, jellyfin_id):
        return JfTitle(jellyfin_id, "movie", "Dune", None, 2021, 100, None, None, "http://p",
                       False, copies=list(self.copies))

    async def can_delete(self):
        return self.can

    async def delete_item(self, item_id):
        if self.delete_error:
            raise self.delete_error
        self.deleted.append(item_id)

    async def refresh(self):
        self.refreshes += 1


class FakeRadarr:
    def __init__(self, file_path=TRACKED):
        self.file_path = file_path

    async def movies_info(self):
        return {100: RadarrMovie(11, None, None, self.file_path)}


def ci(item, path, res=Res.HD, size=100):
    return CopyInfo(item, path, res, False, False, size)


FRESH = [ci("v0", TRACKED, Res.UHD), ci("v1", EXTRA, size=200)]


@pytest.fixture
def sf(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        seed_services(s)
    yield factory
    engine.dispose()


def add_group(sf, kept=0):
    with sf() as s:
        t = Title(kind="movie", name="Dune", year=2021, tmdb_id=100, radarr_id=11, jellyfin_id="m1")
        s.add(t)
        s.flush()
        ids = []
        for i, c in enumerate(FRESH):
            row = Copy(title_id=t.id, jellyfin_item_id=c.item_id, path=c.path, res=int(c.res),
                       size_bytes=c.size_bytes, tracked=i == 0, keep=i == kept)
            s.add(row)
            s.flush()
            ids.append(row.id)
        s.commit()
        return t.id, ids


def mk(jf, radarr=None):
    return Clients(jellyfin=jf, justwatch=None, radarr=radarr or FakeRadarr())


def rows(sf, model):
    with sf() as s:
        return list(s.scalars(select(model).order_by(model.id)))


async def test_delete_untracked_calls_jellyfin_and_writes_history(sf):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    out = await delete_copies(sf, mk(jf), [e])
    assert out == [DeleteOutcome(None, tid, "deleted", "deleted", 200)]
    assert jf.deleted == ["v1"] and jf.refreshes == 1
    assert [c.id for c in rows(sf, Copy)] == [k]
    (h,) = rows(sf, History)
    assert (h.kind, h.source, h.service_name, h.size_bytes) == ("duplicate_delete", "sweeparr", None, 200)
    assert h.title_name == "Dune" and h.actions_json == ["Jellyfin: deleted Dune.1080p.mkv"]


async def test_delete_refuses_kept_and_tracked(sf):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    out = await delete_copies(sf, mk(jf), [k])
    assert [(o.status, o.message) for o in out] == [("skipped", "kept copy")]
    # user keeps the extra copy -> the tracked one is still protected
    tid, (k, e) = add_group(sf, kept=1)
    out = await delete_copies(sf, mk(jf), [k])
    assert [(o.status, o.message) for o in out] == [("skipped", "managed by Radarr")]
    assert jf.deleted == [] and jf.refreshes == 0 and rows(sf, History) == []


async def test_delete_rechecks_tracked_on_fresh_radarr(sf):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    # Radarr now tracks the copy the DB thought was extra
    out = await delete_copies(sf, mk(jf, FakeRadarr(EXTRA)), [e])
    assert out[0].status == "skipped" and out[0].message == "managed by Radarr"
    out = await delete_copies(sf, mk(jf, FakeRadarr(None)), [e])
    assert out[0].message == "Radarr's copy unknown"
    assert jf.deleted == []


async def test_delete_refuses_when_kept_vanished(sf):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin([FRESH[1]])
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert (o.status, o.message) == ("skipped", "kept copy no longer present")
    assert jf.deleted == []


async def test_delete_without_jellyfin_rights_skips(sf):
    tid, (k, e) = add_group(sf)
    for can in (False, None):
        jf = FakeJellyfin(FRESH, can=can)
        (o,) = await delete_copies(sf, mk(jf), [e])
        assert (o.status, o.message) == (
            "skipped", "enable deletion for the Sweeparr user in Jellyfin")
        assert jf.deleted == []
    assert len(rows(sf, Copy)) == 2


async def test_delete_unknown_copy_id_and_empty_item_id(sf):
    tid, (k, e) = add_group(sf)
    with sf() as s:
        s.get(Copy, e).jellyfin_item_id = ""
        s.commit()
    jf = FakeJellyfin([FRESH[0], ci("", EXTRA)])
    out = await delete_copies(sf, mk(jf), [9999, e])
    assert [(o.status, o.message) for o in out] == [
        ("skipped", "copy not found (rescanned?)"),
        ("skipped", "copy has no Jellyfin id"),
    ]
    assert jf.deleted == []


async def test_delete_refuses_main_movie_item(sf):
    tid, (k, e) = add_group(sf)
    with sf() as s:
        s.get(Title, tid).jellyfin_id = "v1"  # the extra copy is the movie item itself
        s.commit()
    jf = FakeJellyfin(FRESH)
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert o.status == "skipped" and "main movie item" in o.message
    assert jf.deleted == []


async def test_delete_copy_gone_from_jellyfin_skips(sf):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin([FRESH[0], ci("v9", OTHER)])
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert (o.status, o.message) == ("skipped", "copy no longer present in Jellyfin")
    assert jf.deleted == []


async def test_delete_jellyfin_error_fails_and_keeps_row(sf):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH, delete_error=UpstreamError("jellyfin", 500, "boom"))
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert o.status == "failed"
    assert len(rows(sf, Copy)) == 2 and rows(sf, History) == [] and jf.refreshes == 0
