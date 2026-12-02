"""Library scan: Jellyfin -> JustWatch/TMDB -> rule engine -> SQLite."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from sweeparr.clients.jellyfin import JellyfinClient, JfTitle
from sweeparr.clients.justwatch import JustWatchClient, map_providers_to_slugs
from sweeparr.domain import (
    Confidence,
    Evaluation,
    LocalMedia,
    Offer,
    ServiceSettings,
    check_to_json,
    local_to_json,
    offer_to_json,
)
from sweeparr.http import UpstreamError
from sweeparr.duplicates import copy_res, suggest_keep
from sweeparr.models import Copy, Service, Title, Unit
from sweeparr.rules import combine, evaluate, evaluate_subtitle_age
from sweeparr.settings_store import SettingsStore

log = logging.getLogger(__name__)

_scan_lock = asyncio.Lock()


@dataclass
class Clients:
    jellyfin: JellyfinClient
    justwatch: JustWatchClient
    radarr: Any = None
    sonarr: Any = None
    tmdb: Any = None
    bazarr: Any = None
    jellyseerr: Any = None
    subtitle_rule: tuple[bool, int] = (False, 30)  # (enabled, days)


@dataclass
class ScanResult:
    titles: int = 0
    units: int = 0
    refreshed: int = 0
    failed: int = 0
    error: str | None = None


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def _resolve_providers(session, clients: Clients) -> None:
    rows = session.scalars(select(Service)).all()
    if any(r.jw_provider_id is None for r in rows):
        mapping = map_providers_to_slugs(await clients.justwatch.providers())
        for r in rows:
            if r.jw_provider_id is None and r.provider_id in mapping:
                r.jw_provider_id = mapping[r.provider_id]
    if clients.tmdb is not None and any(r.tmdb_provider_id is None for r in rows):
        mapping = map_providers_to_slugs(await clients.tmdb.providers())
        for r in rows:
            if r.tmdb_provider_id is None and r.provider_id in mapping:
                r.tmdb_provider_id = mapping[r.provider_id]
    session.commit()


def assumption_basis(ev: Evaluation) -> list[list[str]]:
    """Sorted [check_name, service_id] pairs for the ASSUMED checks of an (unconfirmed) evaluation.

    Stored in Unit.confirmed_assumed_json when the owner confirms; compared on every rescan.
    """
    if ev.offer is None:
        return []
    return sorted(
        [c.name, ev.offer.service_id] for c in ev.checks if c.confidence == Confidence.ASSUMED
    )


def evaluate_unit(
    unit: Unit,
    local: LocalMedia,
    offers: list[Offer],
    services: dict[str, ServiceSettings],
    *,
    season: int | None,
    managed: bool,
) -> Evaluation:
    kw: dict[str, Any] = {"season": season, "managed": managed, "never_suggest": unit.never_suggest}
    ev = evaluate(local, offers, services, user_confirmed=False, **kw)
    if unit.user_confirmed:
        if assumption_basis(ev) != unit.confirmed_assumed_json:  # old flat format/None never match
            unit.user_confirmed = False  # confirmation must not outlive its basis
            unit.confirmed_assumed_json = None
        else:
            ev = evaluate(local, offers, services, user_confirmed=True, **kw)
    return ev


def _normalise(path: str) -> str:
    return path.replace("\\", "/").rstrip("/").casefold()


def _same_file(jf_path: str, radarr_path: str | None) -> bool:
    """Compare `movie folder/filename` so Docker path mappings do not matter."""
    if not radarr_path:
        return False
    tail = lambda p: "/".join(_normalise(p).split("/")[-2:])  # noqa: E731
    return tail(jf_path) == tail(radarr_path)


def _naive_utc(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def _sync_copies(session, title_id: int, t: JfTitle, radarr_path: str | None) -> None:
    old = {
        c.jellyfin_item_id: c for c in session.scalars(select(Copy).where(Copy.title_id == title_id))
    }
    chosen = {c.jellyfin_item_id: (c.keep, c.keep_by_user) for c in old.values() if c.keep_by_user}
    for c in old.values():
        session.delete(c)
    session.flush()
    rows = [
        Copy(
            title_id=title_id,
            jellyfin_item_id=ci.item_id,
            path=ci.path,
            res=copy_res(ci),
            hdr=ci.hdr,
            hebrew_subs=ci.hebrew_subs,
            size_bytes=ci.size_bytes,
            tracked=_same_file(ci.path, radarr_path),
        )
        for ci in t.copies
    ]
    user_kept = next((r for r in rows if chosen.get(r.jellyfin_item_id, (False,))[0]), None)
    if user_kept is not None:  # the user's choice still exists: exactly that copy is kept
        for r in rows:
            r.keep, r.keep_by_user = r is user_kept, r.jellyfin_item_id in chosen
    else:  # no choice, or the chosen copy vanished: re-suggest for the whole group
        suggested = suggest_keep(rows)
        for r in rows:
            r.keep, r.keep_by_user = r is suggested, False
    session.add_all(rows)


async def _fetch_offers(clients: Clients, t: JfTitle) -> list[Offer]:
    jw = await clients.justwatch.find(
        t.kind,
        tmdb_id=t.tmdb_id,
        imdb_id=t.imdb_id,
        title=t.original_title or t.name,
        year=t.year,
    )
    if jw is not None:
        return await clients.justwatch.offers(jw)
    if clients.tmdb is not None and t.tmdb_id is not None:
        return await clients.tmdb.offers(t.kind, t.tmdb_id)
    return []


def subtitle_evaluation(
    clients: Clients, local: LocalMedia, rmovie, date_created: datetime | None, bazarr_hebrew: bool | None
) -> Evaluation:
    """Subtitle-age rule on one movie; shared by the scan and the deleter's fresh re-check."""
    return evaluate_subtitle_age(
        local=local,
        added=_naive_utc((rmovie.added if rmovie else None) or date_created),
        now=_now(),
        days=clients.subtitle_rule[1],
        original_language=rmovie.original_language if rmovie else None,
        bazarr_hebrew=bazarr_hebrew,
        bazarr_connected=clients.bazarr is not None,
    )


async def _run(session, clients: Clients) -> ScanResult:
    result = ScanResult()
    try:
        await _resolve_providers(session, clients)
        library = await clients.jellyfin.library()
        movie_info = await clients.radarr.movies_info() if clients.radarr is not None else {}
        series_map = await clients.sonarr.series_by_tvdb() if clients.sonarr is not None else {}
    except UpstreamError as exc:
        result.error = str(exc)
        return result

    services = {s.provider_id: s for s in SettingsStore(session).services()}
    result.titles = len(library)

    existing = {t.jellyfin_id: t for t in session.scalars(select(Title)).all()}
    present = {t.jellyfin_id for t in library}
    for jid, row in existing.items():
        if jid not in present:  # no FK enforcement: delete units and copies explicitly, then the title
            for u in session.scalars(select(Unit).where(Unit.title_id == row.id)).all():
                session.delete(u)
            for c in session.scalars(select(Copy).where(Copy.title_id == row.id)).all():
                session.delete(c)
            session.delete(row)
    session.commit()

    rows: dict[str, Title] = {}
    for t in library:
        row = existing.get(t.jellyfin_id)
        if row is None:
            row = Title(kind=t.kind, jellyfin_id=t.jellyfin_id, name=t.name)
            session.add(row)
        row.kind, row.name, row.year = t.kind, t.name, t.year
        row.tmdb_id, row.tvdb_id, row.imdb_id = t.tmdb_id, t.tvdb_id, t.imdb_id
        row.poster_url, row.ended = t.poster_url, t.ended
        if t.kind == "movie":
            rm = movie_info.get(t.tmdb_id) if t.tmdb_id is not None else None
            row.radarr_id = rm.id if rm else None
            row.sonarr_id = None
        else:
            row.sonarr_id = series_map.get(t.tvdb_id) if t.tvdb_id is not None else None
            row.radarr_id = None
        rows[t.jellyfin_id] = row
    session.commit()

    for t in library:
        row = rows[t.jellyfin_id]
        try:
            offers = await _fetch_offers(clients, t)
        except UpstreamError as exc:
            log.warning("scan: %s failed: %s", t.name, exc)
            result.failed += 1
            if result.failed * 2 >= len(library):
                result.error = f"too many upstream failures ({result.failed}/{len(library)})"
                return result
            continue

        arr_id = row.radarr_id if t.kind == "movie" else row.sonarr_id
        rmovie = movie_info.get(t.tmdb_id) if t.kind == "movie" and t.tmdb_id is not None else None
        sub_enabled, sub_days = clients.subtitle_rule
        managed = arr_id is not None
        bazarr_subs: bool | None = None
        bazarr_done = False
        offers_json = [offer_to_json(o) for o in offers]
        units = {u.season: u for u in session.scalars(select(Unit).where(Unit.title_id == row.id))}
        seen: set[int | None] = set()
        for season, local in t.units:
            if (
                clients.bazarr is not None
                and local.local_hebrew_subs is not True
                and arr_id is not None
            ):
                if not bazarr_done:
                    bazarr_subs = await clients.bazarr.has_subs(t.kind, arr_id)
                    bazarr_done = True
                if bazarr_subs is True:
                    # feeds the subtitle rule and the display; a Bazarr "no" never turns
                    # unknown Jellyfin stream data (None) into "no Hebrew subtitles"
                    local.local_hebrew_subs = True
            seen.add(season)
            unit = units.get(season)
            if unit is None:
                unit = Unit(title_id=row.id, season=season)
                session.add(unit)
            ev = evaluate_unit(unit, local, offers, services, season=season, managed=managed)
            sub_ev = None
            if sub_enabled and t.kind == "movie" and managed and not unit.never_suggest:
                sub_ev = subtitle_evaluation(clients, local, rmovie, t.date_created, bazarr_subs)
            ev, matched = combine(ev, sub_ev)
            unit.rules_json = matched
            unit.size_bytes = local.size_bytes
            unit.local_json = local_to_json(local)
            unit.offers_json = offers_json
            unit.verdict = ev.verdict.value
            unit.checks_json = [check_to_json(c) for c in ev.checks]
            unit.reason = ev.reason
            unit.evaluated_at = _now()
            result.units += 1
        if t.kind == "movie":
            _sync_copies(session, row.id, t, rmovie.file_path if rmovie else None)
        for season, unit in units.items():
            if season not in seen:
                session.delete(unit)
        session.commit()
        result.refreshed += 1
    return result


async def run_scan(session_factory, clients: Clients) -> ScanResult:
    if _scan_lock.locked():
        return ScanResult(error="scan already running")
    async with _scan_lock:
        with session_factory() as session:
            return await _run(session, clients)
