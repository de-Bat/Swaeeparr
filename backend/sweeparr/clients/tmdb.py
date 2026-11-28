import httpx

from sweeparr.clients.justwatch import slug_for_provider_name
from sweeparr.domain import Offer
from sweeparr.http import UpstreamError, request_with_backoff

BASE_URL = "https://api.themoviedb.org/3"
_PATH_KIND = {"movie": "movie", "series": "tv"}


class TmdbClient:
    def __init__(self, http: httpx.AsyncClient, api_key: str, *, country: str = "IL"):
        self._http = http
        self._api_key = api_key
        self._country = country

    async def _get(self, path: str, **params) -> dict:
        kw: dict = {"params": dict(params)}
        if self._api_key.startswith("eyJ"):  # v4 read-access token
            kw["headers"] = {"Authorization": f"Bearer {self._api_key}"}
        else:
            kw["params"]["api_key"] = self._api_key
        resp = await request_with_backoff(
            self._http, "GET", BASE_URL + path, throttle=None, service="tmdb", **kw
        )
        if resp.status_code >= 400:
            raise UpstreamError("tmdb", resp.status_code, resp.text[:200])
        return resp.json()

    async def _region(self, kind: str, tmdb_id: int) -> dict:
        data = await self._get(f"/{_PATH_KIND[kind]}/{tmdb_id}/watch/providers")
        return (data.get("results") or {}).get(self._country) or {}

    async def watch_providers(self, kind: str, tmdb_id: int) -> list[str]:
        region = await self._region(kind, tmdb_id)
        return [p["provider_name"] for p in region.get("flatrate") or []]

    async def offers(self, kind: str, tmdb_id: int) -> list[Offer]:
        """Quality-unknown FLATRATE offers (used when JustWatch has no match)."""
        region = await self._region(kind, tmdb_id)
        out: list[Offer] = []
        seen: set[str] = set()
        for p in region.get("flatrate") or []:
            slug = slug_for_provider_name(p["provider_name"])
            if slug is None or slug in seen:
                continue
            seen.add(slug)
            out.append(Offer(slug, "FLATRATE", None, None, None, region.get("link"), None))
        return out

    async def providers(self) -> list[tuple[int, str]]:
        seen: dict[int, str] = {}
        for path in ("/watch/providers/movie", "/watch/providers/tv"):
            data = await self._get(path, watch_region=self._country)
            for p in data.get("results") or []:
                seen.setdefault(p["provider_id"], p["provider_name"])
        return list(seen.items())
