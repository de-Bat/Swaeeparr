import hashlib
import json
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from sweeparr.domain import Offer, Res
from sweeparr.http import Throttle, UpstreamError, request_with_backoff
from sweeparr.models import JwCache, Service

GRAPHQL_URL = "https://apis.justwatch.com/graphql"

# Provider display name (normalised: lowercase, "+" -> "plus", alphanumerics only) -> service slug.
# "Apple TV" is JustWatch's name for Apple TV+; "Apple TV Store" (rent/buy) deliberately does not match.
PROVIDER_ALIASES: dict[str, str] = {
    "netflix": "netflix",
    "disneyplus": "disney_plus",
    "disney": "disney_plus",
    "appletvplus": "apple_tv_plus",
    "appletv": "apple_tv_plus",
    "amazonprimevideo": "prime_video",
    "primevideo": "prime_video",
    "amazonprime": "prime_video",
    "hbomax": "hbo_max",
    "max": "hbo_max",
    "yesplus": "yes_plus",
    "yes": "yes_plus",
    "hot": "hot",
}


def normalize_provider_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("+", "plus"))


def slug_for_provider_name(name: str) -> str | None:
    return PROVIDER_ALIASES.get(normalize_provider_name(name))


def map_providers_to_slugs(providers: list[tuple[int, str]]) -> dict[str, int]:
    """Name-match a provider list (JustWatch or TMDB) to service slugs; first match per slug wins."""
    out: dict[str, int] = {}
    for pid, name in providers:
        slug = slug_for_provider_name(name)
        if slug is not None and slug not in out:
            out[slug] = pid
    return out


SEARCH_QUERY = """query($country: Country!, $language: Language!, $filter: TitleFilter, $first: Int!) {
  popularTitles(country: $country, filter: $filter, first: $first) {
    edges { node { id objectType objectId
      content(country: $country, language: $language) {
        title originalTitle originalReleaseYear externalIds { imdbId tmdbId } } } } } }"""

_OFFER_FIELDS = """offers(country: $country, platform: WEB) {
  monetizationType presentationType standardWebURL subtitleLanguages videoTechnology
  package { packageId clearName technicalName } }"""

OFFERS_QUERY = (
    """query($id: ID!, $country: Country!, $language: Language!) {
  node(id: $id) {
    id
    ... on Movie { content(country: $country, language: $language) { title originalReleaseYear } """
    + _OFFER_FIELDS
    + """ }
    ... on Show { content(country: $country, language: $language) { title originalReleaseYear }
      seasons { content(country: $country, language: $language) { seasonNumber } """
    + _OFFER_FIELDS
    + """ } } } }"""
)

PACKAGES_QUERY = """query($country: Country!) {
  packages(country: $country, platform: WEB) { packageId clearName technicalName } }"""

_PRESENTATION = {"SD": Res.SD, "HD": Res.HD, "_4K": Res.UHD}
_HDR_TECH = {"DOLBY_VISION", "HDR10", "HDR10_PLUS", "HDR", "HLG"}
_OBJECT_TYPE = {"movie": "MOVIE", "series": "SHOW"}


@dataclass
class JWTitle:
    jw_id: str
    kind: str
    title: str
    year: int | None
    tmdb_id: int | None
    imdb_id: str | None


def _norm_lang(tag: str) -> str:
    return re.split(r"[-_]", tag.strip().lower())[0]


def _norm_title(t: str | None) -> str:
    return re.sub(r"[\W_]+", "", (t or "").casefold())


def _to_int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class JustWatchClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        session_factory: Callable[[], AbstractContextManager[Session]],
        *,
        country: str = "IL",
        language: str = "he",
        ttl_days: int = 7,
        rate: float = 1.0,
    ):
        self._http = http
        self._session_factory = session_factory
        self._country = country
        self._language = language
        self._ttl = timedelta(days=ttl_days)
        self._throttle = Throttle(rate)

    async def _query(self, query: str, variables: dict[str, Any], *, fresh: bool = False) -> dict:
        raw = query + json.dumps(variables, sort_keys=True)
        key = "jw:" + hashlib.sha256(raw.encode()).hexdigest()
        if not fresh:
            with self._session_factory() as s:
                row = s.get(JwCache, key)
                if row is not None and _utcnow() - row.fetched_at < self._ttl:
                    return row.payload
        resp = await request_with_backoff(
            self._http,
            "POST",
            GRAPHQL_URL,
            throttle=self._throttle,
            service="justwatch",
            json={"query": query, "variables": variables},
        )
        if resp.status_code >= 400:
            raise UpstreamError("justwatch", resp.status_code, resp.text[:200])
        body = resp.json()
        if body.get("errors") or body.get("data") is None:
            raise UpstreamError("justwatch", resp.status_code, f"GraphQL error: {body.get('errors')}")
        data = body["data"]
        with self._session_factory() as s:
            s.merge(JwCache(key=key, fetched_at=_utcnow(), payload=data))
            s.commit()
        return data

    async def find(
        self,
        kind: str,
        *,
        tmdb_id: int | None = None,
        imdb_id: str | None = None,
        title: str,
        year: int | None,
    ) -> JWTitle | None:
        data = await self._query(
            SEARCH_QUERY,
            {
                "country": self._country,
                "language": self._language,
                "first": 10,
                "filter": {"searchQuery": title, "objectTypes": [_OBJECT_TYPE[kind]]},
            },
        )
        cands: list[JWTitle] = []
        original: dict[str, str | None] = {}
        for edge in data["popularTitles"]["edges"]:
            node = edge["node"]
            content = node["content"]
            ext = content.get("externalIds") or {}
            y = content.get("originalReleaseYear") or None
            cands.append(
                JWTitle(node["id"], kind, content["title"], y, _to_int(ext.get("tmdbId")), ext.get("imdbId"))
            )
            original[node["id"]] = content.get("originalTitle")
        if tmdb_id is not None:
            for c in cands:
                if c.tmdb_id == tmdb_id:
                    return c
        if imdb_id is not None:
            for c in cands:
                if c.imdb_id == imdb_id:
                    return c
        # Fallback (never a guess): unique same-year candidate, no conflicting external id, and its
        # original title must equal the caller's title (JW titles are Hebrew, originalTitle is not).
        if year is None:
            return None
        hits = [
            c
            for c in cands
            if c.year == year
            and not (tmdb_id is not None and c.tmdb_id is not None and c.tmdb_id != tmdb_id)
            and not (imdb_id is not None and c.imdb_id is not None and c.imdb_id != imdb_id)
        ]
        if len(hits) != 1:
            return None
        wanted, found = _norm_title(title), _norm_title(original[hits[0].jw_id])
        return hits[0] if wanted and found and wanted == found else None

    def _service_map(self) -> dict[int, str]:
        with self._session_factory() as s:
            rows = s.scalars(select(Service).where(Service.jw_provider_id.is_not(None))).all()
            return {r.jw_provider_id: r.provider_id for r in rows}

    async def offers(self, jw: JWTitle, *, fresh: bool = False) -> list[Offer]:
        data = await self._query(
            OFFERS_QUERY,
            {"id": jw.jw_id, "country": self._country, "language": self._language},
            fresh=fresh,
        )
        node = data.get("node") or {}
        services = self._service_map()
        # One Offer per (service, monetization) for movies, per (service, monetization, season) for
        # shows (quality must never be merged across seasons). JustWatch lists one raw offer per
        # presentation type, merged here within a group.
        groups: dict[tuple[str, str, int | None], dict[str, Any]] = {}

        def add(raw: dict, season: int | None) -> None:
            slug = services.get(raw["package"]["packageId"])
            if slug is None:
                return
            monet = str(raw["monetizationType"]).upper()
            g = groups.setdefault(
                (slug, monet, season),
                {"res": None, "hdr": None, "subs": None, "url": None},
            )
            res = _PRESENTATION.get(raw.get("presentationType"))
            if res is not None and (g["res"] is None or res > g["res"]):
                g["res"] = res
            if _HDR_TECH & set(raw.get("videoTechnology") or []):
                g["hdr"] = True  # absence of a tag is "unknown", never False
            subs = raw.get("subtitleLanguages")
            # Observed live (IL, 2026-11): flatrate offers return subtitleLanguages == [] across the
            # board, so empty means "no data", not "no subtitles" -> leave None (rules fall back to
            # the service's Hebrew default). Only non-empty lists are trusted.
            if isinstance(subs, list) and subs:
                g["subs"] = g["subs"] or []
                for tag in subs:
                    lang = _norm_lang(tag)
                    if lang and lang not in g["subs"]:
                        g["subs"].append(lang)
            g["url"] = g["url"] or raw.get("standardWebURL")

        if jw.kind == "series":
            for season in node.get("seasons") or []:
                num = (season.get("content") or {}).get("seasonNumber")
                if num is None:  # cannot attribute offers to a season: never guess
                    continue
                for raw in season.get("offers") or []:
                    add(raw, num)
        else:
            for raw in node.get("offers") or []:
                add(raw, None)

        return [
            Offer(
                service_id=slug,
                monetization=monet,
                presentation=g["res"],
                hdr=g["hdr"],
                subtitle_langs=g["subs"],
                url=g["url"],
                seasons={season} if season is not None else None,
            )
            for (slug, monet, season), g in groups.items()
        ]

    async def providers(self) -> list[tuple[int, str]]:
        data = await self._query(PACKAGES_QUERY, {"country": self._country})
        return [(p["packageId"], p["clearName"]) for p in data["packages"]]
