from dataclasses import dataclass, field
from datetime import datetime

import httpx

from sweeparr.domain import CopyInfo, LocalMedia, Res
from sweeparr.http import UpstreamError, request_with_backoff
from sweeparr.rules import res_from_width

_HEBREW = {"he", "iw", "heb"}
_SDR = {"SDR", "", None}
_MOVIE_FIELDS = "ProviderIds,MediaSources,ProductionYear,DateCreated"


@dataclass
class JfTitle:
    jellyfin_id: str
    kind: str  # "movie" | "series"
    name: str
    original_title: str | None
    year: int | None
    tmdb_id: int | None
    tvdb_id: int | None
    imdb_id: str | None
    poster_url: str
    ended: bool
    units: list[tuple[int | None, LocalMedia]] = field(default_factory=list)
    copies: list[CopyInfo] = field(default_factory=list)
    date_created: datetime | None = None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_hebrew(lang) -> bool:
    if not lang:
        return False
    return str(lang).lower().replace("_", "-").split("-")[0] in _HEBREW


def _version(source: dict) -> tuple[Res, bool, int, bool]:
    """(res, hdr, size, has_hebrew_subs) of one MediaSource."""
    streams = source.get("MediaStreams") or []
    video = next((s for s in streams if s.get("Type") == "Video"), {})
    width = video.get("Width") or 0
    res = res_from_width(width) if width > 0 else Res.UHD  # unknown -> conservative
    rng = video.get("VideoRangeType") or video.get("VideoRange")
    hdr = rng not in _SDR
    subs = any(s.get("Type") == "Subtitle" and _is_hebrew(s.get("Language")) for s in streams)
    return res, hdr, int(source.get("Size") or 0), subs


def _audio_langs(item: dict) -> list[str] | None:
    """Lowercased audio languages across all versions; None when none are reported."""
    langs: list[str] = []
    for source in item.get("MediaSources") or []:
        for s in source.get("MediaStreams") or []:
            lang = s.get("Language")
            if s.get("Type") == "Audio" and lang:
                lang = str(lang).lower()
                if lang not in langs:
                    langs.append(lang)
    return langs or None


def _copies(item: dict) -> list[CopyInfo]:
    out = []
    for source in item.get("MediaSources") or []:
        res, hdr, size, subs = _version(source)
        out.append(CopyInfo(
            item_id=str(source.get("Id") or ""),
            path=source.get("Path") or "",
            res=res,
            hdr=hdr,
            hebrew_subs=subs,
            size_bytes=size,
        ))
    return out


def _date(value) -> datetime | None:
    if not value:
        return None
    try:
        # Jellyfin emits 7 fractional digits ("...1234567Z"); fromisoformat takes <= 6.
        text = str(value).replace("Z", "+00:00")
        if "." in text:
            head, rest = text.split(".", 1)
            digits = ""
            while rest and rest[0].isdigit():
                digits, rest = digits + rest[0], rest[1:]
            text = f"{head}.{digits[:6]}{rest}"
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _item_media(item: dict) -> LocalMedia | None:
    """One movie/episode: best version's res/hdr, summed size, any Hebrew subs."""
    versions = [_version(s) for s in item.get("MediaSources") or []]
    if not versions:
        return None
    best = max(versions, key=lambda v: (v[0], v[1]))
    return LocalMedia(
        res=best[0],
        hdr=best[1],
        size_bytes=sum(v[2] for v in versions),
        local_hebrew_subs=any(v[3] for v in versions),
        audio_langs=_audio_langs(item),
    )


def _season_media(items: list[LocalMedia]) -> LocalMedia:
    return LocalMedia(
        res=min(m.res for m in items),
        hdr=any(m.hdr for m in items),
        size_bytes=sum(m.size_bytes for m in items),
        local_hebrew_subs=all(m.local_hebrew_subs for m in items),
    )


class JellyfinClient:
    def __init__(self, http: httpx.AsyncClient, url: str, api_key: str):
        self._http = http
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f'MediaBrowser Token="{api_key}"'}

    async def _call(self, method: str, path: str, **params) -> httpx.Response:
        resp = await request_with_backoff(
            self._http,
            method,
            self._url + path,
            throttle=None,
            service="jellyfin",
            headers=self._headers,
            params=params or None,
        )
        if resp.status_code >= 400:
            raise UpstreamError("jellyfin", resp.status_code, resp.text[:200])
        return resp

    async def test(self) -> str:
        return (await self._call("GET", "/System/Info")).json().get("ServerName") or ""

    async def refresh(self) -> None:
        await self._call("POST", "/Library/Refresh")

    async def _items(self, types: str, fields: str) -> list[dict]:
        resp = await self._call(
            "GET", "/Items", Recursive="true", IncludeItemTypes=types, Fields=fields
        )
        return resp.json().get("Items") or []

    def _movie(self, item: dict) -> JfTitle:
        title = self._title(item, "movie")
        media = _item_media(item)
        if media is not None:
            title.units = [(None, media)]
        title.copies = _copies(item)
        title.date_created = _date(item.get("DateCreated"))
        return title

    async def movie_item(self, jellyfin_id: str) -> JfTitle | None:
        """Fresh fetch of one movie; None if Jellyfin no longer has it."""
        resp = await self._call("GET", "/Items", Ids=jellyfin_id, Fields=_MOVIE_FIELDS)
        items = resp.json().get("Items") or []
        return self._movie(items[0]) if items else None

    async def delete_item(self, item_id: str) -> None:
        await self._call("DELETE", f"/Items/{item_id}")

    async def can_delete(self) -> bool | None:
        """Whether the token's user may delete content, else None (unknown).

        The client only holds an API token, which carries no user identity, so
        the user is resolved from GET /Users: the first administrator
        (Policy.IsAdministrator) is used and its Policy.EnableContentDeletion
        returned. Any error or unexpected shape yields None.
        """
        try:
            users = (await self._call("GET", "/Users")).json()
            admin = next(
                u for u in users if (u.get("Policy") or {}).get("IsAdministrator") is True
            )
            value = admin["Policy"].get("EnableContentDeletion")
            return value if isinstance(value, bool) else None
        except (UpstreamError, httpx.HTTPError, ValueError, StopIteration, AttributeError, TypeError):
            return None

    def _title(self, item: dict, kind: str) -> JfTitle:
        ids = item.get("ProviderIds") or {}
        return JfTitle(
            jellyfin_id=item["Id"],
            kind=kind,
            name=item.get("Name") or "",
            original_title=item.get("OriginalTitle") or None,
            year=item.get("ProductionYear"),
            tmdb_id=_int(ids.get("Tmdb")),
            tvdb_id=_int(ids.get("Tvdb")),
            imdb_id=ids.get("Imdb") or None,
            poster_url=f"{self._url}/Items/{item['Id']}/Images/Primary?maxHeight=300",
            ended=item.get("Status") == "Ended",
        )

    async def library(self) -> list[JfTitle]:
        out: list[JfTitle] = []
        for item in await self._items("Movie", _MOVIE_FIELDS):
            out.append(self._movie(item))

        seasons: dict[str, dict[int, list[LocalMedia]]] = {}
        for ep in await self._items("Episode", "MediaSources,ParentIndexNumber,SeriesId"):
            media = _item_media(ep)
            if media is None or not ep.get("SeriesId"):
                continue
            season = ep.get("ParentIndexNumber") or 0
            seasons.setdefault(ep["SeriesId"], {}).setdefault(season, []).append(media)

        for item in await self._items("Series", "ProviderIds,ProductionYear,Status"):
            title = self._title(item, "series")
            by_season = seasons.get(item["Id"], {})
            title.units = [(n, _season_media(by_season[n])) for n in sorted(by_season)]
            out.append(title)
        return out
