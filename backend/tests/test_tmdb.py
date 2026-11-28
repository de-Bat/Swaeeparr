import json
from pathlib import Path

import httpx
import respx

from sweeparr.clients.tmdb import BASE_URL, TmdbClient

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@respx.mock
async def test_tmdb_watch_providers_flatrate_only():
    respx.get(f"{BASE_URL}/movie/438631/watch/providers").mock(
        return_value=httpx.Response(200, json=load("tmdb_watch_providers_movie.json"))
    )
    async with httpx.AsyncClient() as c:
        names = await TmdbClient(c, "key").watch_providers("movie", 438631)
    assert names == ["Netflix", "Apple TV Plus", "Some Local Thing"]


@respx.mock
async def test_tmdb_offers_unknown_quality_and_mapped_services():
    route = respx.get(f"{BASE_URL}/movie/438631/watch/providers").mock(
        return_value=httpx.Response(200, json=load("tmdb_watch_providers_movie.json"))
    )
    async with httpx.AsyncClient() as c:
        offers = await TmdbClient(c, "key").offers("movie", 438631)
    assert route.calls[0].request.url.params["api_key"] == "key"
    assert [o.service_id for o in offers] == ["netflix", "apple_tv_plus"]
    for o in offers:
        assert o.monetization == "FLATRATE"
        assert o.presentation is None and o.hdr is None and o.subtitle_langs is None
        assert o.seasons is None


@respx.mock
async def test_tmdb_no_il_region_gives_nothing():
    respx.get(f"{BASE_URL}/tv/1/watch/providers").mock(
        return_value=httpx.Response(200, json={"id": 1, "results": {}})
    )
    async with httpx.AsyncClient() as c:
        client = TmdbClient(c, "key")
        assert await client.watch_providers("series", 1) == []
        assert await client.offers("series", 1) == []


@respx.mock
async def test_tmdb_providers_merges_movie_and_tv():
    respx.get(f"{BASE_URL}/watch/providers/movie").mock(
        return_value=httpx.Response(200, json=load("tmdb_providers_movie.json"))
    )
    tv = respx.get(f"{BASE_URL}/watch/providers/tv").mock(
        return_value=httpx.Response(200, json=load("tmdb_providers_tv.json"))
    )
    async with httpx.AsyncClient() as c:
        provs = await TmdbClient(c, "key").providers()
    assert tv.calls[0].request.url.params["watch_region"] == "IL"
    assert sorted(provs) == [(8, "Netflix"), (337, "Disney Plus"), (350, "Apple TV Plus")]
