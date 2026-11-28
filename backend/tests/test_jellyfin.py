import json
from pathlib import Path

import httpx
import pytest
import respx

import sweeparr.http as http_mod
from sweeparr.clients.jellyfin import JellyfinClient
from sweeparr.domain import Res
from sweeparr.http import UpstreamError

FIX = Path(__file__).parent / "fixtures"
URL = "http://jf.local:8096"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def fake(_):
        pass

    monkeypatch.setattr(http_mod, "_sleep", fake)


@pytest.fixture
async def jf():
    async with httpx.AsyncClient() as c:
        yield JellyfinClient(c, URL + "/", "KEY")


def mock_library(movies=None, series=None, episodes=None):
    payloads = {
        "Movie": movies or load("jellyfin_movies.json"),
        "Series": series or load("jellyfin_series.json"),
        "Episode": episodes or load("jellyfin_episodes.json"),
    }

    def handler(request):
        return httpx.Response(200, json=payloads[request.url.params["IncludeItemTypes"]])

    return respx.get(URL + "/Items").mock(side_effect=handler)


async def by_name(jf):
    return {t.name: t for t in await jf.library()}


@respx.mock
async def test_movie_best_version_and_summed_size(jf):
    mock_library()
    t = (await by_name(jf))["Dune"]
    assert t.kind == "movie"
    [(season, m)] = t.units
    assert season is None
    assert (m.res, m.hdr, m.size_bytes) == (Res.UHD, True, 68_000_000_000)


@respx.mock
async def test_season_uses_min_resolution(jf):
    mock_library()
    t = (await by_name(jf))["Stranger Things"]
    units = dict(t.units)
    assert sorted(units) == [1, 2]
    assert units[1].res == Res.HD  # 4K + 1080p episodes -> min
    assert units[1].hdr is True  # any HDR episode
    assert units[1].size_bytes == 5_000_000_000
    assert units[2].hdr is False


@respx.mock
async def test_hebrew_sub_detected(jf):
    mock_library()
    titles = await by_name(jf)
    assert titles["Dune"].units[0][1].local_hebrew_subs is True
    assert titles["Old Film"].units[0][1].local_hebrew_subs is False


@respx.mock
async def test_provider_ids_parsed(jf):
    mock_library()
    titles = await by_name(jf)
    d = titles["Dune"]
    assert (d.tmdb_id, d.tvdb_id, d.imdb_id, d.year) == (438631, None, "tt1160419", 2021)
    assert d.original_title == "Dune"
    assert d.poster_url == f"{URL}/Items/m1/Images/Primary?maxHeight=300"
    st = titles["Stranger Things"]
    assert (st.tmdb_id, st.tvdb_id, st.imdb_id) == (66732, 305288, "tt4574334")
    assert titles["Old Film"].original_title is None


@respx.mock
async def test_series_ended_flag_and_empty_series(jf):
    mock_library()
    titles = await by_name(jf)
    assert titles["Stranger Things"].ended is True
    assert titles["Running Show"].ended is False
    assert titles["Empty Show"].units == []


@respx.mock
async def test_auth_header_sent(jf):
    route = mock_library()
    await jf.library()
    assert route.calls[0].request.headers["Authorization"] == 'MediaBrowser Token="KEY"'


@respx.mock
async def test_unknown_width_is_uhd(jf):
    movies = {"Items": [{"Id": "x", "Name": "X", "MediaSources": [
        {"Size": 5, "MediaStreams": [{"Type": "Video"}]}]}]}
    mock_library(movies=movies, series={"Items": []}, episodes={"Items": []})
    [t] = await jf.library()
    assert t.units[0][1].res == Res.UHD and t.units[0][1].hdr is False


@respx.mock
async def test_episode_without_season_goes_to_season_zero(jf):
    eps = {"Items": [{"Id": "e", "SeriesId": "s", "MediaSources": [{"Size": 1, "MediaStreams": [
        {"Type": "Video", "Width": 1280}]}]}]}
    mock_library(movies={"Items": []}, series={"Items": [{"Id": "s", "Name": "S"}]}, episodes=eps)
    [t] = await jf.library()
    assert [n for n, _ in t.units] == [0]


@respx.mock
async def test_test_refresh_and_errors(jf):
    info = respx.get(URL + "/System/Info").mock(
        return_value=httpx.Response(200, json=load("jellyfin_info.json")))
    assert await jf.test() == "Home Jellyfin"
    r = respx.post(URL + "/Library/Refresh").mock(return_value=httpx.Response(204))
    await jf.refresh()
    assert r.called
    info.mock(return_value=httpx.Response(401, text="no"))
    with pytest.raises(UpstreamError) as e:
        await jf.test()
    assert e.value.status == 401
