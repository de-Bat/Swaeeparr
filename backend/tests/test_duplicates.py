import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from sweeparr import deleter, scan
from sweeparr.api import deps
from sweeparr.clients.jellyfin import JfTitle
from sweeparr.clients.radarr import RadarrMovie
from sweeparr.db import get_session
from sweeparr.deleter import DeleteOutcome, delete_copies
from sweeparr.domain import CopyInfo, Res
from sweeparr.duplicates import deletable, group_status, keep_rank, suggest_keep
from sweeparr.media_paths import NOT_MOUNTED
from sweeparr.models import Base, Copy, History, Title
from sweeparr.scan import Clients
from sweeparr.settings_store import SettingsStore, seed_services

API = "/api/v1"

TRACKED = "/movies/Dune (2021)/Dune.2160p.mkv"  # Radarr's file
EXTRA = "/movies/Dune (2021)/Dune.1080p.mkv"
OTHER = "/movies/Dune (2021)/Dune.720p.mkv"


def cp(res=Res.HD, hdr=False, subs=False, size=10, tracked=False, keep=False, **kw):
    return Copy(res=int(res), hdr=hdr, hebrew_subs=subs, size_bytes=size, tracked=tracked,
                keep=keep, jellyfin_item_id=kw.get("item", "x"), path=kw.get("path", "/x"))


def save_mapping(local="/mnt/movies", factory=get_session):
    with factory() as s:
        SettingsStore(s).put(
            "media.path_mappings", [{"jellyfin_prefix": "/movies", "local_prefix": str(local)}]
        )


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


def test_unknown_resolution_ranks_lowest():
    from sweeparr.duplicates import UNKNOWN_RES, copy_res, res_name

    unknown = cp(size=999)
    unknown.res = UNKNOWN_RES
    sd = cp(Res.SD, size=1)
    assert suggest_keep([unknown, sd]) is sd
    assert copy_res(CopyInfo("i", "/p", None, False, False, 1)) == UNKNOWN_RES
    assert res_name(UNKNOWN_RES) == "Unknown" and res_name(int(Res.SD)) == "SD"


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


def seed_group(n_copies=2, kept_tracked=True, name="Dune", size=100, tmdb=None):
    with get_session() as s:
        if tmdb is None:  # each seeded title is its own movie unless told otherwise
            tmdb = 100 + len(s.scalars(select(Title)).all())
        t = Title(kind="movie", name=name, year=2021, poster_url="http://p", tmdb_id=tmdb,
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
    save_mapping()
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
    assert (copies[k]["res"], copies[e]["res"]) == ("UHD", "HD")  # I2: names, not ints
    assert set(copies[e]) == {"copyId", "path", "res", "hdr", "hebrewSubs", "sizeBytes",
                              "tracked", "keep", "deletable", "reason"}


def test_list_marks_unmapped_not_deletable(authed):
    tid, (k, e) = seed_group(2)
    (g,) = authed.get(f"{API}/duplicates").json()
    extra = next(c for c in g["copies"] if c["copyId"] == e)
    assert (extra["deletable"], extra["reason"]) == (False, NOT_MOUNTED)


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
    def __init__(self, copies):
        self.copies, self.refreshes = copies, 0

    async def movie_item(self, jellyfin_id):
        return JfTitle(jellyfin_id, "movie", "Dune", None, 2021, 100, None, None, "http://p",
                       False, copies=list(self.copies))

    async def refresh(self):
        self.refreshes += 1


class FakeRadarr:
    def __init__(self, file_path=TRACKED):
        self.file_path, self.calls = file_path, 0

    async def movies_info(self):
        self.calls += 1
        return {100: RadarrMovie(11, None, None, self.file_path)}


def ci(item, path, res=Res.HD, size=100):
    return CopyInfo(item, path, res, False, False, size)


FRESH = [ci("v0", TRACKED, Res.UHD), ci("v1", EXTRA, size=200)]


@pytest.fixture
def media(tmp_path):
    """The movies folder as mounted inside Sweeparr: Radarr's file (100 B) + an extra (200 B)."""
    folder = tmp_path / "movies" / "Dune (2021)"
    folder.mkdir(parents=True)
    (folder / "Dune.2160p.mkv").write_bytes(b"r" * 100)
    (folder / "Dune.1080p.mkv").write_bytes(b"e" * 200)
    return folder


@pytest.fixture
def sf(tmp_path, media):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        seed_services(s)
    save_mapping(tmp_path / "movies", factory)
    yield factory
    engine.dispose()


def add_group(sf, kept=0, fresh=FRESH):
    with sf() as s:
        t = Title(kind="movie", name="Dune", year=2021, tmdb_id=100, radarr_id=11, jellyfin_id="m1")
        s.add(t)
        s.flush()
        ids = []
        for i, c in enumerate(fresh):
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


def files(folder):
    return sorted(p.name for p in folder.iterdir())


async def test_delete_removes_only_that_file(sf, media):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    out = await delete_copies(sf, mk(jf), [e])
    assert out == [DeleteOutcome(None, tid, "deleted", "deleted", 200, copy_id=e)]
    assert media.is_dir() and files(media) == ["Dune.2160p.mkv"]
    assert jf.refreshes == 1
    assert [c.id for c in rows(sf, Copy)] == [k]
    (h,) = rows(sf, History)
    assert (h.kind, h.source, h.service_name, h.size_bytes) == ("duplicate_delete", "sweeparr", None, 200)
    assert h.title_name == "Dune" and h.actions_json == ["Deleted file Dune.1080p.mkv"]


async def test_delete_refuses_kept_and_tracked(sf, media):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    out = await delete_copies(sf, mk(jf), [k])
    assert [(o.status, o.message) for o in out] == [("skipped", "kept copy")]
    # user keeps the extra copy -> the tracked one is still protected
    with sf() as s:
        for model in (Copy, Title):
            for r in s.scalars(select(model)):
                s.delete(r)
        s.commit()
    tid, (k, e) = add_group(sf, kept=1)
    out = await delete_copies(sf, mk(jf), [k])
    assert [(o.status, o.message) for o in out] == [("skipped", "managed by Radarr")]
    assert len(files(media)) == 2 and jf.refreshes == 0 and rows(sf, History) == []


async def test_delete_refuses_radarr_file_even_if_marked_untracked(sf, media):
    (media / "x").mkdir()
    # Radarr's own file, reached through a Jellyfin path whose tail does not match Radarr's
    alias = "/movies/Dune (2021)/x/../Dune.2160p.mkv"
    fresh = [ci("v0", TRACKED, Res.UHD), ci("v1", alias, size=100)]
    tid, (k, e) = add_group(sf, fresh=fresh)
    (o,) = await delete_copies(sf, mk(FakeJellyfin(fresh)), [e])
    assert (o.status, o.message) == ("skipped", "managed by Radarr")
    assert files(media) == ["Dune.1080p.mkv", "Dune.2160p.mkv", "x"]


async def test_delete_rechecks_tracked_on_fresh_radarr(sf, media):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    # Radarr now tracks the copy the DB thought was extra
    out = await delete_copies(sf, mk(jf, FakeRadarr(EXTRA)), [e])
    assert out[0].status == "skipped" and out[0].message == "managed by Radarr"
    out = await delete_copies(sf, mk(jf, FakeRadarr(None)), [e])
    assert out[0].message == "Radarr's copy unknown"
    assert len(files(media)) == 2


async def test_delete_without_mapping_skips(sf, media):
    with sf() as s:
        SettingsStore(s).put("media.path_mappings", [])
    tid, (k, e) = add_group(sf)
    (o,) = await delete_copies(sf, mk(FakeJellyfin(FRESH)), [e])
    assert (o.status, o.message) == ("skipped", NOT_MOUNTED)
    assert len(files(media)) == 2 and len(rows(sf, Copy)) == 2


async def test_delete_size_mismatch_skips(sf, media):
    (media / "Dune.1080p.mkv").write_bytes(b"e" * 150)
    tid, (k, e) = add_group(sf)
    (o,) = await delete_copies(sf, mk(FakeJellyfin(FRESH)), [e])
    assert (o.status, o.message) == ("skipped", "size mismatch (150 vs 200)")
    assert len(files(media)) == 2


async def test_delete_refuses_when_kept_vanished(sf, media):
    tid, (k, e) = add_group(sf)
    (o,) = await delete_copies(sf, mk(FakeJellyfin([FRESH[1]])), [e])
    assert (o.status, o.message) == ("skipped", "kept copy no longer present")
    assert len(files(media)) == 2


async def test_delete_unknown_copy_id_and_empty_item_id(sf, media):
    tid, (k, e) = add_group(sf)
    with sf() as s:
        s.get(Copy, e).jellyfin_item_id = ""
        s.commit()
    jf = FakeJellyfin([FRESH[0], ci("", EXTRA, size=200)])
    out = await delete_copies(sf, mk(jf), [9999, e])
    assert [o.copy_id for o in out] == [9999, e]
    assert [(o.status, o.message) for o in out] == [
        ("skipped", "copy not found (rescanned?)"),
        ("skipped", "copy has no Jellyfin id"),
    ]
    assert len(files(media)) == 2


async def test_delete_copy_gone_from_jellyfin_skips(sf, media):
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin([FRESH[0], ci("v9", OTHER)])
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert (o.status, o.message) == ("skipped", "copy no longer present in Jellyfin")
    assert len(files(media)) == 2


async def test_delete_os_error_fails_without_history(sf, media, monkeypatch):
    def boom(path):
        raise PermissionError("read-only file system")

    monkeypatch.setattr(deleter.os, "remove", boom)
    tid, (k, e) = add_group(sf)
    jf = FakeJellyfin(FRESH)
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert o.status == "failed" and "read-only file system" in o.message
    assert len(rows(sf, Copy)) == 2 and rows(sf, History) == [] and jf.refreshes == 0


async def test_radarr_fetched_once_per_batch(sf, media):
    _, (k1, e1) = add_group(sf)
    _, (k2, e2) = add_group(sf)
    radarr = FakeRadarr()
    out = await delete_copies(sf, mk(FakeJellyfin(FRESH), radarr), [e1, e2])
    assert out[0].status == "deleted"
    assert out[1].message == "file not found"  # same file, already gone
    assert radarr.calls == 1


# ---- groups across separate Jellyfin items (I8) ---------------------------------------------


class FakeJellyfinById:
    """Separate Jellyfin items of one movie: {jellyfin_id: [CopyInfo]}; missing id -> None."""

    def __init__(self, items):
        self.items, self.fetched, self.refreshes = items, [], 0

    async def movie_item(self, jellyfin_id):
        self.fetched.append(jellyfin_id)
        if jellyfin_id not in self.items:
            return None
        return JfTitle(jellyfin_id, "movie", "Dune", None, 2021, 100, None, None, "http://p",
                       False, copies=list(self.items[jellyfin_id]))

    async def refresh(self):
        self.refreshes += 1


def add_split_group(factory, kept_tracked=True):
    """Dune as two Jellyfin items: m1 holds Radarr's file (v0), m2 an extra copy (v1)."""
    with factory() as s:
        ids = []
        for jid, name, (item, path, res, size, tracked) in (
            ("m1", "Dune", ("v0", TRACKED, 2, 100, True)),
            ("m2", "Dune (extra)", ("v1", EXTRA, 1, 200, False)),
        ):
            t = Title(kind="movie", name=name, year=2021, tmdb_id=100, radarr_id=11, jellyfin_id=jid)
            s.add(t)
            s.flush()
            c = Copy(title_id=t.id, jellyfin_item_id=item, path=path, res=res, size_bytes=size,
                     tracked=tracked, keep=tracked == kept_tracked)
            s.add(c)
            s.flush()
            ids.append((t.id, c.id))
        s.commit()
        return ids


def test_api_groups_separate_items_once(authed):
    save_mapping()
    (t1, k), (t2, e) = add_split_group(get_session)
    (g,) = authed.get(f"{API}/duplicates").json()
    assert (g["titleId"], g["title"], g["status"]) == (t1, "Dune", "ok")
    copies = {c["copyId"]: c for c in g["copies"]}
    assert set(copies) == {k, e}
    assert copies[e]["deletable"] is True and copies[k]["reason"] == "kept copy"
    # keep via either title switches the whole group
    r = authed.post(f"{API}/duplicates/{t2}/keep", json={"copyId": e})
    assert r.status_code == 200 and r.json()["status"] == "import_first"
    with get_session() as s:
        assert {c.id: c.keep for c in s.scalars(select(Copy))} == {k: False, e: True}


async def test_delete_rechecks_every_item_in_group(sf, media):
    (t1, k), (t2, e) = add_split_group(sf)
    jf = FakeJellyfinById({"m1": [FRESH[0]], "m2": [FRESH[1]]})
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert (o.status, o.copy_id, o.freed_bytes) == ("deleted", e, 200)
    assert sorted(jf.fetched) == ["m1", "m2"]
    assert files(media) == ["Dune.2160p.mkv"]


async def test_delete_skips_when_other_item_of_group_gone(sf, media):
    (t1, k), (t2, e) = add_split_group(sf)
    jf = FakeJellyfinById({"m2": [FRESH[1]]})  # the item holding the kept copy vanished
    (o,) = await delete_copies(sf, mk(jf), [e])
    assert (o.status, o.message) == ("skipped", "could not re-check: movie not found in Jellyfin")
    assert len(files(media)) == 2


async def test_delete_split_group_still_protects_radarr_file(sf, media):
    (t1, k), (t2, e) = add_split_group(sf, kept_tracked=False)
    jf = FakeJellyfinById({"m1": [FRESH[0]], "m2": [FRESH[1]]})
    (o,) = await delete_copies(sf, mk(jf), [k])
    assert (o.status, o.message) == ("skipped", "managed by Radarr")
    assert len(files(media)) == 2


# ---- HTTP: delete, keep lock, media-path test ---------------------------------------------


def test_delete_endpoint_http(authed, media, monkeypatch):
    save_mapping(media.parent)
    tid, (k, e) = seed_group(2)
    jf = FakeJellyfin(FRESH)
    monkeypatch.setattr(deps, "build_clients", lambda store, http: mk(jf))
    r = authed.post(f"{API}/duplicates/delete", json={"copyIds": [e, 9999]})
    assert r.status_code == 200
    assert r.json() == [
        {"unitId": None, "titleId": tid, "status": "deleted", "message": "deleted",
         "freedBytes": 200, "copyId": e},
        {"unitId": None, "titleId": 0, "status": "skipped",
         "message": "copy not found (rescanned?)", "freedBytes": 0, "copyId": 9999},
    ]
    assert files(media) == ["Dune.2160p.mkv"]


def test_keep_endpoint_takes_scan_lock(authed, monkeypatch):
    tid, (k, e) = seed_group(2)
    events = []

    class Probe:
        async def __aenter__(self):
            with get_session() as s:  # nothing written yet when the lock is taken
                events.append(("enter", s.get(Copy, e).keep))

        async def __aexit__(self, *exc):
            with get_session() as s:  # already committed when it is released
                events.append(("exit", s.get(Copy, e).keep))

    monkeypatch.setattr(scan, "_scan_lock", Probe())
    assert authed.post(f"{API}/duplicates/{tid}/keep", json={"copyId": e}).status_code == 200
    assert events == [("enter", False), ("exit", True)]


def test_media_paths_test_endpoint(authed, tmp_path):
    (tmp_path / "movies").mkdir()
    save_mapping(tmp_path / "movies")
    r = authed.post(f"{API}/settings/general/media-paths/test")
    assert r.status_code == 200
    (row,) = r.json()
    assert row["jellyfinPrefix"] == "/movies" and row["ok"] is True and row["message"] == "OK"
    draft = [{"jellyfinPrefix": "/tv", "localPrefix": str(tmp_path / "missing")}]
    (row,) = authed.post(f"{API}/settings/general/media-paths/test", json=draft).json()
    assert (row["jellyfinPrefix"], row["ok"]) == ("/tv", False)
    assert row["message"] == "folder not found inside Sweeparr"
    g = authed.get(f"{API}/settings/general").json()
    assert g["mediaPathMappings"][0]["jellyfinPrefix"] == "/movies"
