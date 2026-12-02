"""Delete service: the only code path that removes owner files (via Radarr/Sonarr, or one exact
file from Sweeparr's media mount for untracked duplicate copies).

Never deletes on a guess: every item is re-checked against fresh streaming data first.
"""

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import select

from sweeparr import scan
from sweeparr.api.schemas import PathMapping, load_general
from sweeparr.clients._base import PartialDeleteError
from sweeparr.domain import Evaluation, Offer, Verdict, local_from_json
from sweeparr.http import UpstreamError
from sweeparr.duplicates import (
    copy_res,
    deletable,
    group_of,
    radarr_freed_bytes,
    remaining_copies_warning,
)
from sweeparr.media_paths import map_path, safe_file_for_delete
from sweeparr.models import Copy, History, Title, Unit
from sweeparr.rules import NEVER_SUGGEST, STREAMING_RULE, SUBTITLE_RULE

SUBTITLE_SERVICE_NAME = "No Hebrew subtitles"

log = logging.getLogger(__name__)


def _describe(exc: Exception) -> str:
    return str(exc) if isinstance(exc, UpstreamError) else f"{type(exc).__name__}: {exc}"


@dataclass
class DeleteRequest:
    unit_ids: list[int]
    whole_series: list[int]  # title ids


@dataclass
class DeleteOutcome:
    unit_id: int | None
    title_id: int
    status: Literal["deleted", "skipped", "failed"]
    message: str
    freed_bytes: int
    copy_id: int | None = None  # duplicate-copy deletes only


class _Batch:
    def __init__(self, session, clients: scan.Clients, add_exclusion: bool):
        self.session, self.clients, self.add_exclusion = session, clients, add_exclusion
        self.services = {s.provider_id: s for s in scan.SettingsStore(session).services()}
        self.recheck_cache: dict[int, list[Offer] | str] = {}
        self.outcomes: list[DeleteOutcome] = []
        self.history_ids: dict[int, int] = {}  # id(outcome) -> History.id (deleted outcomes)

    async def _fetch(self, t: Title) -> list[Offer]:
        c = self.clients
        jw = await c.justwatch.find(
            t.kind, tmdb_id=t.tmdb_id, imdb_id=t.imdb_id, title=t.name, year=t.year
        )
        if jw is not None:
            return await c.justwatch.offers(jw, fresh=True)
        if c.tmdb is not None and t.tmdb_id is not None:
            return await c.tmdb.offers(t.kind, t.tmdb_id)
        return []

    async def recheck(self, t: Title) -> list[Offer] | str:
        """Fresh offers for the title (once per batch), or an error message. Never guesses."""
        if t.id not in self.recheck_cache:
            try:
                self.recheck_cache[t.id] = await self._fetch(t)
            except Exception as exc:  # read-only step: any failure skips this item, never the batch
                self.recheck_cache[t.id] = f"could not re-check: {_describe(exc)}"
        return self.recheck_cache[t.id]

    async def recheck_subtitles(self, t: Title) -> Evaluation | str:
        """Subtitle rule on fresh Jellyfin + Radarr + Bazarr data, or an error message."""
        c = self.clients
        try:
            item = await c.jellyfin.movie_item(t.jellyfin_id)
            if item is None or not item.units:
                return "could not re-check: movie not found in Jellyfin"
            rmovie = (await c.radarr.movies_info()).get(t.tmdb_id) if t.tmdb_id is not None else None
            if rmovie is None:
                return "could not re-check: movie not found in Radarr"
            local = item.units[0][1]
            bazarr_subs = None
            if c.bazarr is not None and local.local_hebrew_subs is not True:
                bazarr_subs = await c.bazarr.has_subs("movie", t.radarr_id)
                if bazarr_subs is True:  # same as the scan: never overrides unknown with "no"
                    local.local_hebrew_subs = True
            return scan.subtitle_evaluation(c, local, rmovie, item.date_created, bazarr_subs)
        except Exception as exc:  # read-only step: any failure skips this item, never the batch
            return f"could not re-check: {_describe(exc)}"

    async def recheck_unit(self, t: Title, u: Unit) -> Evaluation | str:
        """A passing REMOVE evaluation if any matched rule still holds on fresh data, else why not."""
        rules = u.rules_json if u.rules_json is not None else [STREAMING_RULE]  # v1 rows
        reasons: list[str] = []
        if STREAMING_RULE in rules:
            offers = await self.recheck(t)
            if isinstance(offers, str):
                reasons.append(offers)
            else:
                ev = self.evaluate(t, u, offers)
                if ev.verdict == Verdict.REMOVE:
                    return ev
                reasons.append(f"re-check: {ev.reason}")
        if SUBTITLE_RULE in rules:
            if t.kind != "movie" or not self.clients.subtitle_rule[0]:
                reasons.append("re-check: subtitle rule disabled")
            elif u.never_suggest:
                reasons.append(f"re-check: {NEVER_SUGGEST}")
            else:
                sub = await self.recheck_subtitles(t)
                if isinstance(sub, str):
                    reasons.append(sub)
                elif sub.verdict == Verdict.REMOVE:
                    return sub
                else:
                    reasons.append(f"re-check: {sub.reason}")
        return "; ".join(reasons) or "re-check: no matching rule"

    def evaluate(self, t: Title, u: Unit, offers: list[Offer]) -> Evaluation:
        ev = scan.evaluate_unit(
            u,
            local_from_json(u.local_json),
            offers,
            self.services,
            season=u.season,
            managed=True,
        )
        self.session.commit()  # evaluate_unit may drop a stale confirmation
        return ev

    def add(self, unit_id, title_id, status, message, freed=0) -> DeleteOutcome:
        o = DeleteOutcome(unit_id, title_id, status, message, freed)
        self.outcomes.append(o)
        return o

    def service_name(self, ev: Evaluation) -> str | None:
        if ev.offer is None:
            return SUBTITLE_SERVICE_NAME  # only the subtitle rule yields REMOVE without an offer
        svc = self.services.get(ev.offer.service_id)
        return svc.name if svc else None

    def arr_problem(self, t: Title) -> str | None:
        if t.kind == "movie":
            if t.radarr_id is None:
                return "not managed by Radarr"
            return None if self.clients.radarr is not None else "Radarr is not configured"
        if t.sonarr_id is None:
            return "not managed by Sonarr"
        return None if self.clients.sonarr is not None else "Sonarr is not configured"

    def record(self, t: Title, season, size, service, actions, warnings, kind="delete") -> int:
        row = History(
            kind=kind,
            at=scan._now(),
            title_name=t.name,
            season=season,
            size_bytes=size,
            service_name=service,
            actions_json=actions,
            warnings_json=warnings,
        )
        self.session.add(row)
        self.session.commit()
        return row.id

    async def finish(
        self, unit_id, t: Title, season, size, ev, actions, delete_units, clear, warnings=()
    ) -> None:
        """Success path. History row + unit removal are committed BEFORE any side step."""
        hid = self.record(t, season, size, self.service_name(ev), actions, list(warnings))
        for u in delete_units:
            self.session.delete(u)
        self.session.commit()
        message = "; ".join(["deleted", *(f"warning: {w}" for w in warnings)])
        o = self.add(unit_id, t.id, "deleted", message, size)
        self.history_ids[id(o)] = hid
        seerr = self.clients.jellyseerr
        if clear and seerr is not None and t.tmdb_id is not None:
            try:
                if await seerr.clear_request(t.kind, t.tmdb_id):
                    self.amend(o, action="Jellyseerr: request cleared")
            except Exception as exc:  # post-delete: must never abort the batch
                self.amend(o, warning=f"Jellyseerr: could not clear request: {exc}")

    def amend(self, o: DeleteOutcome, *, action: str | None = None, warning: str | None = None):
        row = self.session.get(History, self.history_ids[id(o)])
        if action:
            row.actions_json = [*(row.actions_json or []), action]
        if warning:
            row.warnings_json = [*(row.warnings_json or []), warning]
            o.message += f"; warning: {warning}"
        self.session.commit()

    async def run_arr(self, call, t, unit_id, season, size, ev):
        """Run an arr delete. Returns actions on success, None after recording a failure."""
        try:
            return await call()
        except PartialDeleteError as exc:  # before UpstreamError: it is a subclass
            warnings = [f"partially deleted: {exc.cause}"]
            self.record(t, season, 0, self.service_name(ev), list(exc.actions), warnings)
            self.add(unit_id, t.id, "failed", warnings[0])
        except UpstreamError as exc:
            self.add(unit_id, t.id, "failed", str(exc))
        except Exception as exc:  # malformed arr response etc.: unmonitor may have happened
            arr = "Radarr" if t.kind == "movie" else "Sonarr"
            msg = f"unexpected error: {type(exc).__name__}: {exc}"
            self.record(
                t, season, 0, self.service_name(ev), [f"{arr}: unmonitor may have been applied"], [msg]
            )
            self.add(unit_id, t.id, "failed", msg)
        return None

    async def delete_unit(self, unit_id: int) -> None:
        u = self.session.get(Unit, unit_id)
        if u is None:
            self.add(unit_id, 0, "skipped", "unit not found")
            return
        t = self.session.get(Title, u.title_id)
        if t is None:
            self.add(unit_id, u.title_id, "skipped", "title not found")
            return
        if u.verdict != Verdict.REMOVE.value:
            self.add(unit_id, t.id, "skipped", "not approved")
            return
        problem = self.arr_problem(t)
        if problem:
            self.add(unit_id, t.id, "skipped", problem)
            return
        ev = await self.recheck_unit(t, u)
        if isinstance(ev, str):
            self.add(unit_id, t.id, "skipped", ev)
            return

        if t.kind == "movie":
            def call():
                return self.clients.radarr.delete_files_and_unmonitor(
                    t.radarr_id, add_exclusion=self.add_exclusion
                )
        else:
            def call():
                return self.clients.sonarr.delete_season(t.sonarr_id, u.season)

        size, warnings = u.size_bytes, []
        if t.kind == "movie":
            # Radarr deletes only its own file: extra copies stay (and keep their Duplicates group)
            copies = group_of(self.session, t)
            size = radarr_freed_bytes(u.size_bytes, copies)
            warning = remaining_copies_warning(copies)
            warnings = [warning] if warning else []
        actions = await self.run_arr(call, t, unit_id, u.season, size, ev)
        if actions is None:
            return
        # Jellyseerr clear wipes the whole media entry: only safe for movies
        await self.finish(
            unit_id, t, u.season, size, ev, list(actions), [u], t.kind == "movie", warnings
        )

    async def delete_whole_series(self, title_id: int, requested_units: list[int]) -> None:
        t = self.session.get(Title, title_id)
        if t is None:
            self.add(None, title_id, "skipped", "title not found")
            return

        def skip(reason: str) -> None:
            self.add(None, t.id, "skipped", reason)
            for uid in requested_units:
                self.add(uid, t.id, "skipped", reason)

        units = list(
            self.session.scalars(select(Unit).where(Unit.title_id == t.id).order_by(Unit.season))
        )
        if t.kind != "series":
            return skip("not a series")
        if not t.ended:
            return skip("series has not ended")
        if not units:
            return skip("no seasons to delete")
        problem = self.arr_problem(t)
        if problem:
            return skip(problem)
        for u in units:
            if u.verdict != Verdict.REMOVE.value:
                return skip(f"season {u.season} not approved")
        offers = await self.recheck(t)
        if isinstance(offers, str):
            return skip(offers)
        try:
            with_files = await self.clients.sonarr.seasons_with_files(t.sonarr_id)
        except Exception as exc:  # read-only step: skip this series, never abort the batch
            return skip(f"could not re-check: {_describe(exc)}")
        evaluated = {u.season for u in units}
        for n in sorted(with_files):
            if n not in evaluated:
                return skip(f"season {n} not evaluated")
        first_ev = None
        for u in units:
            ev = self.evaluate(t, u, offers)
            if ev.verdict != Verdict.REMOVE:
                return skip(f"re-check: season {u.season}: {ev.reason}")
            first_ev = first_ev or ev
        assert first_ev is not None
        size = sum(u.size_bytes for u in units)

        actions = await self.run_arr(
            lambda: self.clients.sonarr.delete_series(t.sonarr_id, add_exclusion=self.add_exclusion),
            t,
            None,
            None,
            size,
            first_ev,
        )
        if actions is None:
            return
        await self.finish(None, t, None, size, first_ev, list(actions), units, True)

    async def refresh_jellyfin(self) -> None:
        deleted = [o for o in self.outcomes if o.status == "deleted"]
        if not deleted:
            return
        try:
            await self.clients.jellyfin.refresh()
        except Exception as exc:  # post-delete: never lose the outcomes
            self.amend(deleted[-1], warning=f"Jellyfin: refresh failed: {exc}")


async def delete_items(
    session_factory, clients: scan.Clients, req: DeleteRequest, *, add_exclusion: bool
) -> list[DeleteOutcome]:
    # Wait (never reject) so a scan and a delete batch can not interleave.
    async with scan._scan_lock:
        with session_factory() as session:
            batch = _Batch(session, clients, add_exclusion)
            whole = list(dict.fromkeys(req.whole_series))
            by_title: dict[int, list[int]] = {}
            singles: list[int] = []
            for uid in dict.fromkeys(req.unit_ids):
                u = session.get(Unit, uid)
                if u is not None and u.title_id in whole:
                    by_title.setdefault(u.title_id, []).append(uid)
                else:
                    singles.append(uid)
            for uid in singles:
                await batch.delete_unit(uid)
            for tid in whole:
                await batch.delete_whole_series(tid, by_title.get(tid, []))
            await batch.refresh_jellyfin()
            return batch.outcomes


def _basename(path: str) -> str:
    return re.split(r"[\\/]", path.rstrip("\\/"))[-1]


class _CopyBatch:
    """Deletes untracked duplicate copies: one exact file each, re-checked on fresh data."""

    def __init__(self, batch: _Batch, mappings: list[PathMapping]):
        self.batch, self.session, self.clients = batch, batch.session, batch.clients
        self.mappings = mappings
        self._radarr: dict | str | None = None

    async def radarr_info(self) -> dict | str:
        """Fresh Radarr movies, fetched once per batch, or an error message."""
        if self._radarr is None:
            try:
                self._radarr = await self.clients.radarr.movies_info()
            except Exception as exc:  # read-only step: skip copies, never abort the batch
                self._radarr = f"could not re-check: {_describe(exc)}"
        return self._radarr

    async def fresh_group(
        self, t: Title, stored: list[Copy], kept_item_id: str
    ) -> tuple[list[Copy], str | None] | str:
        """(the group's copies rebuilt from fresh Jellyfin data for every title in the group + fresh
        Radarr data, Radarr's file path), or why not."""
        if self.clients.radarr is None:
            return "Radarr is not configured"
        info = await self.radarr_info()
        if isinstance(info, str):
            return info
        rmovie = info.get(t.tmdb_id) if t.tmdb_id is not None else None
        radarr_path = rmovie.file_path if rmovie else None
        group: list[Copy] = []
        for title_id in dict.fromkeys(c.title_id for c in stored):
            member = self.session.get(Title, title_id)
            if member is None or not member.jellyfin_id:
                return "could not re-check: movie not found in Jellyfin"
            try:
                item = await self.clients.jellyfin.movie_item(member.jellyfin_id)
            except Exception as exc:  # read-only step: any failure skips this copy, never the batch
                return f"could not re-check: {_describe(exc)}"
            if item is None:
                return "could not re-check: movie not found in Jellyfin"
            if t.tmdb_id is not None and item.tmdb_id != t.tmdb_id:
                return "copy changed since the last scan; rescan first"
            group.extend(
                Copy(
                    title_id=member.id,
                    jellyfin_item_id=ci.item_id,
                    path=ci.path,
                    res=copy_res(ci),
                    hdr=ci.hdr,
                    hebrew_subs=ci.hebrew_subs,
                    size_bytes=ci.size_bytes,
                    tracked=scan._same_file(ci.path, radarr_path),
                    keep=bool(kept_item_id) and ci.item_id == kept_item_id,
                )
                for ci in item.copies
            )
        return group, radarr_path

    def is_radarr_file(self, target: Copy, local: Path, radarr_path: str | None) -> bool:
        if not radarr_path:
            return False
        if scan._same_file(target.path, radarr_path):
            return True
        mapped = map_path(radarr_path, self.mappings)
        return mapped is not None and mapped.resolve(strict=False) == local

    async def delete_copy(self, copy_id: int) -> None:
        before = len(self.batch.outcomes)
        await self._delete_copy(copy_id)
        for o in self.batch.outcomes[before:]:
            o.copy_id = copy_id

    async def _delete_copy(self, copy_id: int) -> None:
        b = self.batch
        row = self.session.get(Copy, copy_id)
        if row is None:
            b.add(None, 0, "skipped", "copy not found (rescanned?)")
            return
        t = self.session.get(Title, row.title_id)
        if t is None or not t.jellyfin_id:
            b.add(None, row.title_id, "skipped", "title not found")
            return
        if not row.jellyfin_item_id:
            b.add(None, t.id, "skipped", "copy has no Jellyfin id")
            return
        stored = group_of(self.session, t)  # every Jellyfin item of this movie
        kept = next((c for c in stored if c.keep), None)
        fresh = await self.fresh_group(t, stored, kept.jellyfin_item_id if kept else "")
        if isinstance(fresh, str):
            b.add(None, t.id, "skipped", fresh)
            return
        group, radarr_path = fresh
        target = next(
            (c for c in group if c.jellyfin_item_id == row.jellyfin_item_id and c.title_id == t.id), None
        )
        if target is None:
            b.add(None, t.id, "skipped", "copy no longer present in Jellyfin")
            return
        if scan._normalise(target.path) != scan._normalise(row.path):
            b.add(None, t.id, "skipped", "copy changed since the last scan; rescan first")
            return
        if any(c.keep for c in group):
            reason = deletable(target, group)
        else:  # never delete a copy while the one meant to stay is unaccounted for
            reason = "kept copy no longer present"
        if reason is not None:
            b.add(None, t.id, "skipped", reason)
            return
        local = safe_file_for_delete(target.path, target.size_bytes, self.mappings)
        if isinstance(local, str):
            b.add(None, t.id, "skipped", local)
            return
        if self.is_radarr_file(target, local, radarr_path):
            b.add(None, t.id, "skipped", "managed by Radarr")
            return
        try:
            os.remove(local)
        except OSError as exc:
            b.add(None, t.id, "failed", f"could not delete file: {exc}")
            return
        size = target.size_bytes
        hid = b.record(
            t, None, size, None, [f"Deleted file {_basename(target.path)}"], [],
            kind="duplicate_delete",
        )
        self.session.delete(row)
        self.session.commit()
        o = b.add(None, t.id, "deleted", "deleted", size)
        b.history_ids[id(o)] = hid


async def delete_copies(session_factory, clients: scan.Clients, copy_ids: list[int]) -> list[DeleteOutcome]:
    """Delete untracked duplicate copies (exact files via the media path mappings).
    Waits for any running scan."""
    async with scan._scan_lock:
        with session_factory() as session:
            mappings = load_general(scan.SettingsStore(session)).media_path_mappings
            batch = _Batch(session, clients, add_exclusion=False)
            copies = _CopyBatch(batch, mappings)
            for cid in dict.fromkeys(copy_ids):
                await copies.delete_copy(cid)
            await batch.refresh_jellyfin()
            return batch.outcomes
