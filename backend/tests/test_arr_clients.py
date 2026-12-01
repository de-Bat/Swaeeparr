import copy
import json
from datetime import datetime

import httpx
import pytest
import respx

import sweeparr.http as http_mod
from sweeparr.clients._base import PartialDeleteError
from sweeparr.clients.bazarr import BazarrClient
from sweeparr.clients.jellyseerr import JellyseerrClient
from sweeparr.clients.radarr import RadarrClient
from sweeparr.clients.sonarr import SonarrClient
from sweeparr.http import UpstreamError

RADARR = "http://radarr.local:7878"
SONARR = "http://sonarr.local:8989"
SEERR = "http://seerr.local:5055"
BAZARR = "http://bazarr.local:6767"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def fake(_):
        pass

    monkeypatch.setattr(http_mod, "_sleep", fake)


@pytest.fixture
async def http():
    async with httpx.AsyncClient() as c:
        yield c


def body(call):
    return json.loads(call.request.content)


def mock_radarr(files=()):
    editor = respx.put(RADARR + "/api/v3/movie/editor").mock(
        return_value=httpx.Response(202, json=[])
    )
    respx.get(RADARR + "/api/v3/movie/5").mock(
        return_value=httpx.Response(
            200, json={"id": 5, "tmdbId": 438631, "title": "Dune", "year": 2021}
        )
    )
    mf = respx.get(RADARR + "/api/v3/moviefile", params={"movieId": "5"}).mock(
        return_value=httpx.Response(200, json=[{"id": i, "movieId": 5} for i in files])
    )
    dels = {
        i: respx.delete(RADARR + f"/api/v3/moviefile/{i}").mock(return_value=httpx.Response(200))
        for i in files
    }
    excl = respx.post(RADARR + "/api/v3/exclusions").mock(return_value=httpx.Response(201, json={}))
    return editor, mf, dels, excl


@respx.mock
async def test_radarr_test_and_movies_by_tmdb(http):
    rd = RadarrClient(http, RADARR + "/", "KEY")
    s = respx.get(RADARR + "/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"version": "5.2.0"})
    )
    assert await rd.test() == "5.2.0"
    assert s.calls[0].request.headers["X-Api-Key"] == "KEY"
    respx.get(RADARR + "/api/v3/movie").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": 1, "tmdbId": 10, "hasFile": True},
                {"id": 2, "tmdbId": 20, "hasFile": False},
                {"id": 3, "tmdbId": 30},
            ],
        )
    )
    assert await rd.movies_by_tmdb() == {10: 1}


@respx.mock
async def test_movies_info_parses_added_language_path(http):
    movies = respx.get(RADARR + "/api/v3/movie").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 1,
                    "tmdbId": 10,
                    "hasFile": True,
                    "added": "2026-10-01T12:00:00Z",
                    "originalLanguage": {"id": 1, "name": "Hebrew"},
                    "movieFile": {"path": "/movies/A (2026)/A.mkv"},
                },
                {"id": 2, "tmdbId": 20, "hasFile": True},
                {"id": 3, "tmdbId": 30, "hasFile": False, "added": "2026-10-01T12:00:00Z"},
            ],
        )
    )
    info = await RadarrClient(http, RADARR, "K").movies_info()
    assert movies.call_count == 1
    assert set(info) == {10, 20}
    assert info[10].id == 1
    assert info[10].added == datetime(2026, 10, 1, 12, 0)
    assert info[10].original_language == "hebrew"
    assert info[10].file_path == "/movies/A (2026)/A.mkv"
    assert info[20].added is None and info[20].original_language is None
    assert info[20].file_path is None


@respx.mock
async def test_movies_by_tmdb_unchanged(http):
    movies = respx.get(RADARR + "/api/v3/movie").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": 1, "tmdbId": 10, "hasFile": True},
                {"id": 2, "tmdbId": 20, "hasFile": False},
            ],
        )
    )
    assert await RadarrClient(http, RADARR, "K").movies_by_tmdb() == {10: 1}
    assert movies.call_count == 1


@respx.mock
async def test_radarr_unmonitor_then_delete_files(http):
    editor, _, dels, excl = mock_radarr(files=[11, 12])
    order = []

    def rec(name):
        def handler(request):
            order.append(name)
            return httpx.Response(200, json=[])

        return handler

    editor.side_effect = rec("unmonitor")
    for i, route in dels.items():
        route.side_effect = rec(f"del{i}")
    actions = await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(
        5, add_exclusion=False
    )
    assert order == ["unmonitor", "del11", "del12"]
    assert body(editor.calls[0]) == {"movieIds": [5], "monitored": False}
    assert actions == ["Radarr: unmonitored", "Radarr: deleted 2 file(s)"]
    assert not excl.called


@respx.mock
async def test_radarr_exclusion_only_when_enabled(http):
    _, _, _, excl = mock_radarr(files=[11])
    actions = await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(
        5, add_exclusion=True
    )
    assert body(excl.calls[0]) == {"tmdbId": 438631, "movieTitle": "Dune", "movieYear": 2021}
    assert actions[-1] == "Radarr: added import exclusion"


@respx.mock
async def test_radarr_no_files_still_unmonitors(http):
    editor, _, _, _ = mock_radarr(files=[])
    actions = await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(
        5, add_exclusion=False
    )
    assert editor.called
    assert actions == ["Radarr: unmonitored", "Radarr: no files to delete"]


@respx.mock
async def test_radarr_unmonitor_failure_deletes_nothing(http):
    editor, mf, dels, excl = mock_radarr(files=[11])
    editor.mock(return_value=httpx.Response(400, text="bad"))
    with pytest.raises(UpstreamError):
        await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(5, add_exclusion=True)
    assert not mf.called and not dels[11].called and not excl.called


SERIES = {
    "id": 7,
    "tvdbId": 305288,
    "title": "Stranger Things",
    "monitored": True,
    "seasons": [
        {"seasonNumber": 0, "monitored": False},
        {"seasonNumber": 1, "monitored": True},
        {"seasonNumber": 2, "monitored": True},
    ],
}


def mock_sonarr():
    respx.get(SONARR + "/api/v3/series/7").mock(
        return_value=httpx.Response(200, json=copy.deepcopy(SERIES))
    )
    put = respx.put(SONARR + "/api/v3/series/7").mock(return_value=httpx.Response(202, json={}))
    respx.get(SONARR + "/api/v3/episode", params={"seriesId": "7", "seasonNumber": "1"}).mock(
        return_value=httpx.Response(200, json=[{"id": 101}, {"id": 102}])
    )
    mon = respx.put(SONARR + "/api/v3/episode/monitor").mock(
        return_value=httpx.Response(202, json=[])
    )
    files = respx.get(SONARR + "/api/v3/episodefile", params={"seriesId": "7"}).mock(
        return_value=httpx.Response(
            200,
            json=[
                {"id": 1, "seasonNumber": 1, "seriesId": 7},
                {"id": 2, "seasonNumber": 1, "seriesId": 7},
                {"id": 3, "seasonNumber": 2, "seriesId": 7},
            ],
        )
    )
    bulk = respx.delete(SONARR + "/api/v3/episodefile/bulk").mock(
        return_value=httpx.Response(200, json={})
    )
    excl = respx.post(SONARR + "/api/v3/importlistexclusion").mock(
        return_value=httpx.Response(201, json={})
    )
    return put, mon, files, bulk, excl


@respx.mock
async def test_sonarr_test_and_series_by_tvdb(http):
    sn = SonarrClient(http, SONARR, "KEY")
    respx.get(SONARR + "/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"version": "4.0.1"})
    )
    assert await sn.test() == "4.0.1"
    respx.get(SONARR + "/api/v3/series").mock(
        return_value=httpx.Response(200, json=[{"id": 7, "tvdbId": 305288}, {"id": 8}])
    )
    assert await sn.series_by_tvdb() == {305288: 7}


@respx.mock
async def test_sonarr_delete_season_keeps_series_monitored(http):
    put, mon, _, bulk, excl = mock_sonarr()
    actions = await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    sent = body(put.calls[0])
    assert sent["monitored"] is True
    assert {s["seasonNumber"]: s["monitored"] for s in sent["seasons"]} == {
        0: False,
        1: False,
        2: True,
    }
    assert body(mon.calls[0]) == {"episodeIds": [101, 102], "monitored": False}
    assert body(bulk.calls[0]) == {"episodeFileIds": [1, 2]}
    assert not excl.called
    assert actions == ["Sonarr: unmonitored season 1", "Sonarr: deleted 2 file(s)"]


@respx.mock
async def test_sonarr_delete_season_no_files_skips_delete(http):
    _, mon, files, bulk, _ = mock_sonarr()
    files.mock(return_value=httpx.Response(200, json=[{"id": 3, "seasonNumber": 2, "seriesId": 7}]))
    actions = await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    assert mon.called and not bulk.called
    assert actions[-1] == "Sonarr: no files to delete"


@respx.mock
async def test_sonarr_unmonitor_failure_deletes_nothing(http):
    put, _, files, bulk, _ = mock_sonarr()
    put.mock(return_value=httpx.Response(400, text="bad"))
    with pytest.raises(UpstreamError):
        await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    assert not files.called and not bulk.called


@respx.mock
async def test_sonarr_delete_series_with_exclusion(http):
    put, _, _, bulk, excl = mock_sonarr()
    actions = await SonarrClient(http, SONARR, "K").delete_series(7, add_exclusion=True)
    sent = body(put.calls[0])
    assert sent["monitored"] is False and all(not s["monitored"] for s in sent["seasons"])
    assert body(bulk.calls[0]) == {"episodeFileIds": [1, 2, 3]}
    assert body(excl.calls[0]) == {"tvdbId": 305288, "title": "Stranger Things"}
    assert actions == [
        "Sonarr: unmonitored series",
        "Sonarr: deleted 3 file(s)",
        "Sonarr: added import exclusion",
    ]


@respx.mock
async def test_sonarr_delete_series_without_exclusion(http):
    _, _, _, _, excl = mock_sonarr()
    await SonarrClient(http, SONARR, "K").delete_series(7, add_exclusion=False)
    assert not excl.called


@respx.mock
async def test_jellyseerr_clear_request(http):
    js = JellyseerrClient(http, SEERR, "KEY")
    respx.get(SEERR + "/api/v1/movie/10").mock(
        return_value=httpx.Response(200, json={"id": 10, "mediaInfo": {"id": 55}})
    )
    d = respx.delete(SEERR + "/api/v1/media/55").mock(return_value=httpx.Response(204))
    assert await js.clear_request("movie", 10) is True
    assert d.calls[0].request.headers["X-Api-Key"] == "KEY"
    respx.get(SEERR + "/api/v1/tv/20").mock(
        return_value=httpx.Response(200, json={"id": 20, "mediaInfo": {"id": 56}})
    )
    respx.delete(SEERR + "/api/v1/media/56").mock(return_value=httpx.Response(204))
    assert await js.clear_request("series", 20) is True


@respx.mock
async def test_jellyseerr_clear_request_missing_returns_false(http):
    js = JellyseerrClient(http, SEERR, "K")
    respx.get(SEERR + "/api/v1/movie/10").mock(return_value=httpx.Response(200, json={"id": 10}))
    d = respx.delete(url__regex=SEERR + r"/api/v1/media/.*").mock(return_value=httpx.Response(204))
    assert await js.clear_request("movie", 10) is False
    respx.get(SEERR + "/api/v1/movie/11").mock(return_value=httpx.Response(404, text="nf"))
    assert await js.clear_request("movie", 11) is False
    assert not d.called


@respx.mock
async def test_jellyseerr_errors_raise(http):
    js = JellyseerrClient(http, SEERR, "K")
    respx.get(SEERR + "/api/v1/movie/10").mock(
        return_value=httpx.Response(200, json={"mediaInfo": {"id": 55}})
    )
    respx.delete(SEERR + "/api/v1/media/55").mock(return_value=httpx.Response(403, text="no"))
    with pytest.raises(UpstreamError) as e:
        await js.clear_request("movie", 10)
    assert e.value.status == 403
    respx.get(SEERR + "/api/v1/status").mock(
        return_value=httpx.Response(200, json={"version": "2.0.0"})
    )
    assert await js.test() == "2.0.0"


@respx.mock
async def test_bazarr_has_subs(http):
    bz = BazarrClient(http, BAZARR, "KEY")
    m = respx.get(BAZARR + "/api/movies", params={"radarrid[]": "5"}).mock(
        return_value=httpx.Response(
            200, json={"data": [{"subtitles": [{"code2": "he", "path": "/x.srt"}]}]}
        )
    )
    assert await bz.has_subs("movie", 5) is True
    assert m.calls[0].request.headers["X-API-KEY"] == "KEY"
    m.mock(return_value=httpx.Response(200, json={"data": [{"subtitles": [{"code2": "en"}]}]}))
    assert await bz.has_subs("movie", 5) is False
    e = respx.get(BAZARR + "/api/episodes", params={"seriesid[]": "7"}).mock(
        return_value=httpx.Response(
            200, json={"data": [{"subtitles": [{"code2": "he"}]}, {"subtitles": []}]}
        )
    )
    assert await bz.has_subs("series", 7) is False
    e.mock(return_value=httpx.Response(200, json={"data": [{"subtitles": [{"code2": "he"}]}]}))
    assert await bz.has_subs("series", 7) is True


@respx.mock
async def test_bazarr_has_subs_none_on_error_or_unknown_shape(http):
    bz = BazarrClient(http, BAZARR, "K")
    m = respx.get(BAZARR + "/api/movies").mock(return_value=httpx.Response(500))
    assert await bz.has_subs("movie", 5) is None
    for resp in (
        httpx.Response(401, text="no"),
        httpx.Response(200, json={"weird": 1}),
        httpx.Response(200, json={"data": []}),
        httpx.Response(200, json={"data": [{"nosubs": 1}]}),
        httpx.Response(200, text="<html>"),
    ):
        m.mock(return_value=resp)
        assert await bz.has_subs("movie", 5) is None
    m.mock(side_effect=httpx.ConnectError("down"))
    assert await bz.has_subs("movie", 5) is None


@respx.mock
async def test_radarr_partial_delete_error_carries_actions(http):
    _, _, dels, excl = mock_radarr(files=[11, 12])
    dels[12].mock(return_value=httpx.Response(500))
    with pytest.raises(PartialDeleteError) as e:
        await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(5, add_exclusion=True)
    assert e.value.actions == ["Radarr: unmonitored", "Radarr: deleted 1 file(s)"]
    assert isinstance(e.value.cause, UpstreamError) and e.value.status == 500
    assert not excl.called


@respx.mock
async def test_radarr_moviefile_404_treated_as_deleted(http):
    _, _, dels, _ = mock_radarr(files=[11, 12])
    dels[11].mock(return_value=httpx.Response(404, text="gone"))
    actions = await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(
        5, add_exclusion=False
    )
    assert actions == [
        "Radarr: unmonitored",
        "Radarr: deleted 1 file(s)",
        "Radarr: 1 file(s) already gone",
    ]


@respx.mock
async def test_sonarr_exclusion_failure_after_delete_is_partial(http):
    _, _, _, _, excl = mock_sonarr()
    excl.mock(return_value=httpx.Response(400, text="exists"))
    with pytest.raises(PartialDeleteError) as e:
        await SonarrClient(http, SONARR, "K").delete_series(7, add_exclusion=True)
    assert e.value.actions == ["Sonarr: unmonitored series", "Sonarr: deleted 3 file(s)"]
    assert e.value.status == 400


@respx.mock
async def test_sonarr_delete_season_episode_monitor_failure_deletes_nothing(http):
    _, mon, files, bulk, _ = mock_sonarr()
    mon.mock(return_value=httpx.Response(400, text="bad"))
    with pytest.raises(PartialDeleteError) as e:
        await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    assert e.value.actions == ["Sonarr: unmonitored season 1"]
    assert e.value.status == 400
    assert not files.called and not bulk.called


@respx.mock
async def test_sonarr_delete_season_episode_list_failure_is_partial(http):
    _, _, files, bulk, _ = mock_sonarr()
    respx.get(SONARR + "/api/v3/episode", params={"seriesId": "7", "seasonNumber": "1"}).mock(
        return_value=httpx.Response(500)
    )
    with pytest.raises(PartialDeleteError) as e:
        await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    assert e.value.actions == ["Sonarr: unmonitored season 1"]
    assert not files.called and not bulk.called


@respx.mock
async def test_radarr_foreign_file_aborts_before_any_delete(http):
    _, mf, dels, excl = mock_radarr(files=[11, 12])
    mf.mock(
        return_value=httpx.Response(
            200, json=[{"id": 11, "movieId": 5}, {"id": 12, "movieId": 99}]
        )
    )
    with pytest.raises(PartialDeleteError) as e:
        await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(5, add_exclusion=True)
    assert e.value.actions == ["Radarr: unmonitored"]
    assert "not scoped" in e.value.message
    assert not dels[11].called and not dels[12].called and not excl.called


@respx.mock
async def test_radarr_file_without_movie_id_aborts(http):
    _, mf, dels, _ = mock_radarr(files=[11])
    mf.mock(return_value=httpx.Response(200, json=[{"id": 11}]))
    with pytest.raises(PartialDeleteError):
        await RadarrClient(http, RADARR, "K").delete_files_and_unmonitor(5, add_exclusion=False)
    assert not dels[11].called


@respx.mock
@pytest.mark.parametrize("bad", [{"id": 3, "seasonNumber": 1, "seriesId": 8}, {"id": 3, "seasonNumber": 1}])
async def test_sonarr_foreign_file_aborts_season_delete(http, bad):
    _, _, files, bulk, _ = mock_sonarr()
    files.mock(
        return_value=httpx.Response(200, json=[{"id": 1, "seasonNumber": 1, "seriesId": 7}, bad])
    )
    with pytest.raises(PartialDeleteError) as e:
        await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    assert e.value.actions == ["Sonarr: unmonitored season 1"]
    assert "not scoped" in e.value.message
    assert not bulk.called


@respx.mock
async def test_sonarr_foreign_file_aborts_series_delete(http):
    _, _, files, bulk, excl = mock_sonarr()
    files.mock(
        return_value=httpx.Response(
            200,
            json=[{"id": 1, "seasonNumber": 1, "seriesId": 7}, {"id": 2, "seasonNumber": 1, "seriesId": 9}],
        )
    )
    with pytest.raises(PartialDeleteError) as e:
        await SonarrClient(http, SONARR, "K").delete_series(7, add_exclusion=True)
    assert e.value.actions == ["Sonarr: unmonitored series"]
    assert not bulk.called and not excl.called


@respx.mock
async def test_sonarr_seasons_with_files_rejects_foreign_file(http):
    _, _, files, _, _ = mock_sonarr()
    files.mock(return_value=httpx.Response(200, json=[{"id": 1, "seasonNumber": 1, "seriesId": 8}]))
    with pytest.raises(UpstreamError):
        await SonarrClient(http, SONARR, "K").seasons_with_files(7)


@respx.mock
async def test_redirect_is_upstream_error(http):
    respx.get(RADARR + "/api/v3/system/status").mock(
        return_value=httpx.Response(302, headers={"Location": "/login"})
    )
    with pytest.raises(UpstreamError) as e:
        await RadarrClient(http, RADARR, "K").test()
    assert e.value.status == 302


@respx.mock
async def test_sonarr_bulk_delete_404_treated_as_deleted(http):
    _, _, _, bulk, _ = mock_sonarr()
    bulk.mock(return_value=httpx.Response(404, text="gone"))
    actions = await SonarrClient(http, SONARR, "K").delete_season(7, 1)
    assert actions[-1] == "Sonarr: 2 file(s) already gone"


@respx.mock
async def test_sonarr_seasons_with_files(http):
    mock_sonarr()
    assert await SonarrClient(http, SONARR, "K").seasons_with_files(7) == {1, 2}
