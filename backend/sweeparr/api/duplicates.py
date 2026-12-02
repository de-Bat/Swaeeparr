"""Duplicate movie copies: list groups, choose the kept copy, delete untracked copies."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sweeparr import scan
from sweeparr.api import deps
from sweeparr.api.candidates import OutcomeView, badges_for_unit, services_map
from sweeparr.api.deps import get_db, get_http
from sweeparr.api.schemas import CamelModel, PathMapping, load_general
from sweeparr.db import get_session
from sweeparr.deleter import delete_copies
from sweeparr.domain import ServiceSettings
from sweeparr.duplicates import deletable, group_status, res_name
from sweeparr.media_paths import NOT_MOUNTED, map_path
from sweeparr.models import Copy, Title, Unit
from sweeparr.settings_store import SettingsStore

router = APIRouter(tags=["duplicates"])


def _copy_view(c: Copy, group: list[Copy], mappings: list[PathMapping]) -> dict:
    """Static checks only (no file access); the delete path re-checks everything on fresh data."""
    reason = deletable(c, group)
    if reason is None and map_path(c.path, mappings) is None:
        reason = NOT_MOUNTED
    return {
        "copyId": c.id,
        "path": c.path,
        "res": res_name(c.res),
        "hdr": c.hdr,
        "hebrewSubs": c.hebrew_subs,
        "sizeBytes": c.size_bytes,
        "tracked": c.tracked,
        "keep": c.keep,
        "deletable": reason is None,
        "reason": reason,
    }


def _group_view(
    db: Session,
    title: Title,
    group: list[Copy],
    services: dict[str, ServiceSettings],
    mappings: list[PathMapping],
) -> dict:
    unit = db.scalars(select(Unit).where(Unit.title_id == title.id).order_by(Unit.id)).first()
    return {
        "titleId": title.id,
        "title": title.name,
        "year": title.year,
        "posterUrl": title.poster_url,
        "status": group_status(group),
        # what resolving the group frees: every copy except the kept one
        "reclaimableBytes": sum(c.size_bytes for c in group if not c.keep),
        "badges": badges_for_unit(unit, services) if unit is not None else [],
        "copies": [_copy_view(c, group, mappings) for c in group],
    }


def _mappings(db: Session) -> list[PathMapping]:
    return load_general(SettingsStore(db)).media_path_mappings


def _title_copies(db: Session, title_id: int) -> list[Copy]:
    return list(db.scalars(select(Copy).where(Copy.title_id == title_id).order_by(Copy.id)))


def duplicate_groups(db: Session) -> list[dict]:
    """Every title with 2+ copies as a group view, largest reclaimable first."""
    by_title: dict[int, list[Copy]] = {}
    for c in db.scalars(select(Copy).order_by(Copy.id)):
        by_title.setdefault(c.title_id, []).append(c)
    services = services_map(db)
    mappings = _mappings(db)
    groups = []
    for title_id, group in by_title.items():
        title = db.get(Title, title_id)
        if title is None or len(group) < 2:
            continue
        groups.append(_group_view(db, title, group, services, mappings))
    groups.sort(key=lambda g: g["reclaimableBytes"], reverse=True)
    return groups


@router.get("/duplicates")
async def duplicates(db: Session = Depends(get_db)) -> list[dict]:
    return duplicate_groups(db)


class KeepBody(CamelModel):
    copy_id: int


@router.post("/duplicates/{title_id}/keep")
async def keep(title_id: int, body: KeepBody, db: Session = Depends(get_db)) -> dict:
    async with scan._scan_lock:  # a scan replaces Copy rows; never interleave with it
        db.expire_all()
        title = db.get(Title, title_id)
        group = _title_copies(db, title_id) if title is not None else []
        if not any(c.id == body.copy_id for c in group):
            raise HTTPException(404, "Copy not found (rescanned?)")
        for c in group:
            c.keep, c.keep_by_user = c.id == body.copy_id, True
        db.commit()
        return _group_view(db, title, group, services_map(db), _mappings(db))


class CopyOutcomeView(OutcomeView):
    copy_id: int | None


class DeleteCopiesBody(CamelModel):
    copy_ids: list[int] = Field(default_factory=list)


@router.post("/duplicates/delete")
async def delete(
    body: DeleteCopiesBody, db: Session = Depends(get_db), http=Depends(get_http)
) -> list[CopyOutcomeView]:
    clients = deps.build_clients(SettingsStore(db), http)
    outcomes = await delete_copies(get_session, clients, body.copy_ids)
    return [
        CopyOutcomeView(
            copy_id=o.copy_id,
            unit_id=o.unit_id,
            title_id=o.title_id,
            status=o.status,
            message=o.message,
            freed_bytes=o.freed_bytes,
        )
        for o in outcomes
    ]
