import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import respx

import sweeparr.http as http_mod
from sweeparr.clients.justwatch import (
    GRAPHQL_URL,
    JustWatchClient,
    JWTitle,
    map_providers_to_slugs,
    slug_for_provider_name,
)
from sweeparr.db import get_session, init_db
from sweeparr.domain import LocalMedia, Res, ServiceSettings, Verdict
from sweeparr.rules import evaluate
from sweeparr.http import UpstreamError
from sweeparr.models import JwCache, Service
from sweeparr.settings_store import seed_services

FIX = Path(__file__).parent / "fixtures"
# service slug -> JustWatch packageId (see fixtures)
JW_IDS = {"netflix": 8, "hbo_max": 1899}

DUNE_2021 = JWTitle("tm305113", "movie", "חולית", 2021, 438631, "tt1160419")
STRANGER = JWTitle("ts38796", "series", "דברים", 2016, 342640, "tt4574334")


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def fake(_):
        pass

    monkeypatch.setattr(http_mod, "_sleep", fake)


@pytest.fixture
def db(tmp_path):
    init_db(tmp_path / "t.db")
    with get_session() as s:
        seed_services(s)
        for slug, jid in JW_IDS.items():
            s.get(Service, slug).jw_provider_id = jid
        s.commit()


@pytest.fixture
async def jw(db):
    async with httpx.AsyncClient() as c:
        yield JustWatchClient(c, get_session, rate=1000)


def mock_gql(*payloads):
    return respx.post(GRAPHQL_URL).mock(
        side_effect=[httpx.Response(200, json=p) for p in payloads]
    )


@respx.mock
async def test_find_by_tmdb_id_exact(jw):
    mock_gql(load("justwatch_search_dune.json"))
    t = await jw.find("movie", tmdb_id=438631, title="Dune", year=1999)  # year ignored on id match
    assert t is not None
    assert (t.jw_id, t.kind, t.year, t.tmdb_id, t.imdb_id) == ("tm305113", "movie", 2021, 438631, "tt1160419")


@respx.mock
async def test_find_title_year_fallback_picks_unique_year(jw):
    mock_gql(load("justwatch_search_dune.json"))
    t = await jw.find("movie", title="Dune", year=1984)
    assert t is not None and t.jw_id == "tm166964" and t.tmdb_id == 841


@respx.mock
async def test_find_title_year_fallback_rejects_wrong_year(jw):
    # Remake pair: candidates exist for 1984 / 2020 / 2021; asking for 2022 must not guess.
    mock_gql(load("justwatch_search_dune.json"))
    assert await jw.find("movie", title="Dune", year=2022) is None


@respx.mock
async def test_find_title_year_fallback_rejects_multiple_hits(jw):
    data = copy.deepcopy(load("justwatch_search_dune.json"))
    data["data"]["popularTitles"]["edges"][1]["node"]["content"]["originalReleaseYear"] = 2021
    mock_gql(data)
    assert await jw.find("movie", title="Dune", year=2021) is None


def _null_id_search(original_title):
    return {"data": {"popularTitles": {"edges": [{"node": {
        "id": "tm1", "objectType": "MOVIE", "objectId": 1,
        "content": {"title": "סרט", "originalTitle": original_title,
                    "originalReleaseYear": 2010, "externalIds": {"imdbId": None, "tmdbId": None}}}}]}}}


@respx.mock
async def test_find_title_year_fallback_rejects_null_ids_title_mismatch(jw):
    mock_gql(_null_id_search("Something Else Entirely"))
    assert await jw.find("movie", tmdb_id=5, imdb_id="tt5", title="Inception", year=2010) is None


@respx.mock
async def test_find_title_year_fallback_accepts_original_title_match(jw):
    mock_gql(_null_id_search("Inception"))
    t = await jw.find("movie", tmdb_id=5, imdb_id="tt5", title="inception!", year=2010)
    assert t is not None and t.jw_id == "tm1"


@respx.mock
async def test_find_fallback_rejects_empty_titles(jw):
    mock_gql(_null_id_search(""))
    assert await jw.find("movie", title="", year=2010) is None
    mock_gql(_null_id_search(""))
    assert await jw.find("movie", title="!!!", year=2010) is None  # normalises to ""
    mock_gql(_null_id_search(None))
    assert await jw.find("movie", title="Inception", year=2010) is None


@respx.mock
async def test_find_rejects_year_match_with_conflicting_tmdb_id(jw):
    mock_gql(load("justwatch_search_dune.json"))
    assert await jw.find("movie", tmdb_id=999999, title="Dune", year=2021) is None


@respx.mock
async def test_find_series_uses_show_object_type(jw):
    route = mock_gql(load("justwatch_search_series.json"))
    t = await jw.find("series", tmdb_id=342640, title="Stranger Things", year=2016)
    assert t is not None and t.jw_id == "ts38796" and t.kind == "series"
    sent = json.loads(route.calls[0].request.content)
    assert sent["variables"]["filter"]["objectTypes"] == ["SHOW"]
    assert sent["variables"]["country"] == "IL"


@respx.mock
async def test_offers_movie_parses_presentation_and_subs(jw):
    mock_gql(load("justwatch_offers_movie_uhd.json"))
    offers = await jw.offers(DUNE_2021)
    flat = [o for o in offers if o.monetization == "FLATRATE"]
    assert len(flat) == 1
    o = flat[0]
    assert o.service_id == "hbo_max"
    assert o.presentation == Res.UHD
    assert o.hdr is True
    assert "he" in o.subtitle_langs
    assert o.subtitle_langs == ["he", "en"]  # normalised to base codes, de-duplicated
    assert o.seasons is None
    assert o.url.startswith("https://www.hbomax.com/")
    # packages with no service mapping (Apple TV Store) are dropped
    assert {x.service_id for x in offers} == {"hbo_max"}


@respx.mock
async def test_offers_hd_without_hdr_data_is_none(jw):
    mock_gql(load("justwatch_offers_movie.json"))
    (o,) = await jw.offers(DUNE_2021)
    assert o.presentation == Res.HD
    assert o.hdr is None
    assert o.subtitle_langs is None  # JW [] means "no data", not "no subtitles"


@respx.mock
async def test_offers_empty_subs_list_is_none(jw):
    mock_gql(load("justwatch_offers_movie.json"))  # real recording: subtitleLanguages == []
    (o,) = await jw.offers(DUNE_2021)
    assert o.subtitle_langs is None


@respx.mock
async def test_offers_he_subs_fixture_yields_he(jw):
    mock_gql(load("justwatch_offers_movie_uhd.json"))
    o = next(x for x in await jw.offers(DUNE_2021) if x.monetization == "FLATRATE")
    assert "he" in o.subtitle_langs


@respx.mock
async def test_offers_missing_subs_field_is_none(jw):
    mock_gql(load("justwatch_offers_movie_nosubs.json"))
    (o,) = await jw.offers(DUNE_2021)
    assert o.subtitle_langs is None


@respx.mock
async def test_offers_series_emits_one_offer_per_season(jw):
    mock_gql(load("justwatch_offers_series_multi.json"))
    offers = await jw.offers(STRANGER)
    by_service: dict[str, set[int]] = {}
    for o in offers:
        assert o.seasons is not None and len(o.seasons) == 1
        by_service.setdefault(o.service_id, set()).update(o.seasons)
    assert by_service == {"netflix": {1, 2, 3, 4, 5}, "hbo_max": {1, 2}}
    assert len(offers) == 7
    assert all(o.presentation == Res.HD for o in offers if o.service_id == "netflix")


def _show_offers(*seasons):
    """seasons: (number, [(presentationType, videoTechnology)...]) all Netflix FLATRATE."""
    def raw(pt, tech):
        return {
            "monetizationType": "FLATRATE", "presentationType": pt, "standardWebURL": "http://nf/x",
            "subtitleLanguages": [], "videoTechnology": tech,
            "package": {"packageId": 8, "clearName": "Netflix", "technicalName": "netflix"},
        }

    return {"data": {"node": {"id": "ts1", "content": {"title": "x", "originalReleaseYear": 2016},
        "seasons": [{"content": {"seasonNumber": n}, "offers": [raw(pt, t) for pt, t in offs]}
                    for n, offs in seasons]}}}


@respx.mock
async def test_series_season_quality_is_not_merged_across_seasons(jw):
    mock_gql(_show_offers((1, [("SD", [])]), (2, [("HD", ["DOLBY_VISION"])])))
    offers = {next(iter(o.seasons)): o for o in await jw.offers(STRANGER)}
    assert offers[1].presentation == Res.SD and offers[1].hdr is None
    assert offers[2].presentation == Res.HD and offers[2].hdr is True


@respx.mock
async def test_series_s1_sd_s2_hd_local_hd_keeps_s1_removes_s2(jw):
    mock_gql(_show_offers((1, [("SD", [])]), (2, [("HD", [])])))
    offers = await jw.offers(STRANGER)
    services = {"netflix": ServiceSettings("netflix", "Netflix", True, "yes", True)}
    local = LocalMedia(Res.HD, False, 100, None)
    s1 = evaluate(local, offers, services, season=1)
    s2 = evaluate(local, offers, services, season=2)
    assert s1.verdict == Verdict.KEEP
    assert any(c.name == "quality" and c.confidence == "fail" for c in s1.checks)
    assert s2.verdict == Verdict.REMOVE


@respx.mock
async def test_cache_hit_skips_network(jw):
    route = mock_gql(load("justwatch_offers_movie.json"), load("justwatch_offers_movie.json"))
    first = await jw.offers(DUNE_2021)
    second = await jw.offers(DUNE_2021)
    assert route.call_count == 1
    assert first == second


@respx.mock
async def test_cache_expired_refetches(jw):
    route = mock_gql(load("justwatch_offers_movie.json"), load("justwatch_offers_movie.json"))
    await jw.offers(DUNE_2021)
    with get_session() as s:
        row = s.query(JwCache).one()
        row.fetched_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=8)
        s.commit()
    await jw.offers(DUNE_2021)
    assert route.call_count == 2


@respx.mock
async def test_fresh_bypasses_cache_read_but_writes(jw):
    route = mock_gql(load("justwatch_offers_movie.json"), load("justwatch_offers_movie.json"))
    await jw.offers(DUNE_2021)
    await jw.offers(DUNE_2021, fresh=True)
    assert route.call_count == 2
    await jw.offers(DUNE_2021)  # served from the refreshed cache
    assert route.call_count == 2


@respx.mock
async def test_graphql_errors_raise_upstream_error(jw):
    mock_gql({"errors": [{"message": "boom"}], "data": None})
    with pytest.raises(UpstreamError):
        await jw.offers(DUNE_2021)


@respx.mock
async def test_providers_lists_il_packages(jw):
    mock_gql(load("justwatch_packages.json"))
    provs = await jw.providers()
    assert (8, "Netflix") in provs and (1899, "HBO Max") in provs


@pytest.mark.parametrize(
    "name,slug",
    [
        ("Netflix", "netflix"),
        ("Disney Plus", "disney_plus"),
        ("Disney+", "disney_plus"),
        ("Apple TV Plus", "apple_tv_plus"),
        ("Apple TV+", "apple_tv_plus"),
        ("Apple TV", "apple_tv_plus"),
        ("Amazon Prime Video", "prime_video"),
        ("Prime Video", "prime_video"),
        ("Max", "hbo_max"),
        ("HBO Max", "hbo_max"),
        ("yes+", "yes_plus"),
        ("HOT", "hot"),
        ("Apple TV Store", None),
        ("Crunchyroll", None),
    ],
)
def test_provider_name_matching(name, slug):
    assert slug_for_provider_name(name) == slug


def test_map_providers_to_slugs():
    pairs = [(8, "Netflix"), (2, "Apple TV Store"), (350, "Apple TV"), (119, "Amazon Prime Video")]
    assert map_providers_to_slugs(pairs) == {"netflix": 8, "apple_tv_plus": 350, "prime_video": 119}
