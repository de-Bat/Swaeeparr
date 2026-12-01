from collections.abc import AsyncIterator

import httpx
from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from sweeparr.api.schemas import load_general
from sweeparr.clients.bazarr import BazarrClient
from sweeparr.clients.jellyfin import JellyfinClient
from sweeparr.clients.jellyseerr import JellyseerrClient
from sweeparr.clients.justwatch import JustWatchClient
from sweeparr.clients.radarr import RadarrClient
from sweeparr.clients.sonarr import SonarrClient
from sweeparr.clients.tmdb import TmdbClient
from sweeparr.db import get_session
from sweeparr.domain import Connection
from sweeparr.scan import Clients
from sweeparr.settings_store import SettingsStore

CONNECTION_NAMES = ("jellyfin", "radarr", "sonarr", "jellyseerr", "bazarr", "tmdb")
_URL_CLIENTS = {
    "jellyfin": JellyfinClient,
    "radarr": RadarrClient,
    "sonarr": SonarrClient,
    "jellyseerr": JellyseerrClient,
    "bazarr": BazarrClient,
}


async def get_db() -> AsyncIterator[Session]:
    with get_session() as session:
        yield session


def get_http(request: Request) -> httpx.AsyncClient:
    return request.app.state.http


def make_client(name: str, http: httpx.AsyncClient, conn: Connection | None, **kw):
    """Build one service client from a stored connection, or None if it is incomplete."""
    if conn is None or not conn.api_key:
        return None
    if name == "tmdb":
        return TmdbClient(http, conn.api_key, country=kw.get("country", "IL"))
    if not conn.url:
        return None
    return _URL_CLIENTS[name](http, conn.url, conn.api_key)


def build_clients(store: SettingsStore, http: httpx.AsyncClient) -> Clients:
    """Clients for a scan/delete from stored connections. 409 if Jellyfin is not configured."""
    country = store.get("country", "IL")
    made = {n: make_client(n, http, store.connection(n), country=country) for n in CONNECTION_NAMES}
    if made["jellyfin"] is None:
        raise HTTPException(409, "Jellyfin not configured")
    general = load_general(store)
    justwatch = JustWatchClient(
        http,
        get_session,
        country=country,
        ttl_days=general.cache_ttl_days,
        rate=general.throttle_rate,
    )
    return Clients(
        jellyfin=made["jellyfin"],
        justwatch=justwatch,
        radarr=made["radarr"],
        sonarr=made["sonarr"],
        tmdb=made["tmdb"],
        bazarr=made["bazarr"],
        jellyseerr=made["jellyseerr"],
        subtitle_rule=(general.subtitle_rule_enabled, general.subtitle_rule_days),
    )
