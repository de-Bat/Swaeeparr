"""Candidate/unit views and unit actions (confirm, never-suggest, delete)."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from sweeparr import scan
from sweeparr.api import deps
from sweeparr.api.deps import get_db, get_http
from sweeparr.api.schemas import CamelModel, load_general
from sweeparr.deleter import DeleteRequest, delete_items
from sweeparr.db import get_session
from sweeparr.domain import (
    Offer,
    Res,
    ServiceSettings,
    Verdict,
    local_from_json,
    offer_from_json,
    check_to_json,
)
from sweeparr.models import Title, Unit
from sweeparr.rules import evaluate
from sweeparr.settings_store import SettingsStore

router = APIRouter(tags=["candidates"])

DEFAULT_VERDICTS = "remove,likely_remove"


def _managed(title: Title) -> bool:
    return (title.radarr_id if title.kind == "movie" else title.sonarr_id) is not None


def _offer_view(unit: Unit, title: Title, services: dict[str, ServiceSettings]) -> dict | None:
    if not unit.local_json or not unit.offers_json:
        return None
    ev = evaluate(
        local_from_json(unit.local_json),
        [offer_from_json(o) for o in unit.offers_json],
        services,
        season=unit.season,
        managed=_managed(title),
        user_confirmed=unit.user_confirmed,
        never_suggest=unit.never_suggest,
    )
    o = ev.offer
    if o is None:
        return None
    svc = services.get(o.service_id)
    return {
        "service": svc.name if svc else o.service_id,
        "presentation": None if o.presentation is None else Res(o.presentation).name,
        "hdr": o.hdr,
        "subtitles": o.subtitle_langs,
        "url": o.url,
    }


def badges_for_unit(unit: Unit, services: dict[str, ServiceSettings]) -> list[dict]:
    """Informational streaming badges: FLATRATE offers on services with show_badge, best per service."""
    best: dict[str, Offer] = {}
    for raw in unit.offers_json or []:
        o = offer_from_json(raw)
        svc = services.get(o.service_id)
        if o.monetization != "FLATRATE" or svc is None or not svc.show_badge:
            continue
        cur = best.get(o.service_id)
        if cur is None or _pres_rank(o) > _pres_rank(cur):
            best[o.service_id] = o
    return [
        {
            "service": services[sid].name,
            "presentation": None if o.presentation is None else Res(o.presentation).name,
            "url": o.url,
        }
        for sid, o in sorted(best.items(), key=lambda kv: services[kv[0]].name.casefold())
    ]


def _pres_rank(o: Offer) -> int:
    return -1 if o.presentation is None else int(o.presentation)


def unit_view(unit: Unit, title: Title, services: dict[str, ServiceSettings]) -> dict:
    local = local_from_json(unit.local_json) if unit.local_json else None
    return {
        "unitId": unit.id,
        "titleId": title.id,
        "kind": title.kind,
        "title": title.name,
        "year": title.year,
        "season": unit.season,
        "posterUrl": title.poster_url,
        "sizeBytes": unit.size_bytes,
        "local": None
        if local is None
        else {"res": local.res.name, "hdr": local.hdr, "hebrewSubs": local.local_hebrew_subs},
        "offer": _offer_view(unit, title, services),
        "badges": badges_for_unit(unit, services),
        "checks": unit.checks_json or [],
        "verdict": unit.verdict,
        "reason": unit.reason,
        "neverSuggest": unit.never_suggest,
        "userConfirmed": unit.user_confirmed,
    }


def load_units(db: Session) -> list[tuple[Unit, Title]]:
    rows = db.execute(select(Unit, Title).join(Title, Unit.title_id == Title.id)).all()
    return [(u, t) for u, t in rows]


def services_map(db: Session) -> dict[str, ServiceSettings]:
    return {s.provider_id: s for s in SettingsStore(db).services()}


def parse_verdicts(raw: str) -> set[str]:
    return {v.strip() for v in raw.split(",") if v.strip()}


def _sort_key(sort: str):
    if sort == "title":
        return lambda r: (r["title"].casefold(), r["season"] or 0)
    if sort == "year":
        return lambda r: (r["year"] or 0, r["title"].casefold())
    return lambda r: r["sizeBytes"]


@router.get("/candidates")
async def candidates(
    verdict: str = DEFAULT_VERDICTS,
    sort: str = Query("size", pattern="^(size|title|year)$"),
    dir: str = Query("desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
) -> list[dict]:
    wanted = parse_verdicts(verdict)
    services = services_map(db)
    rows = [unit_view(u, t, services) for u, t in load_units(db) if u.verdict in wanted]
    rows.sort(key=_sort_key(sort), reverse=(dir == "desc"))
    return rows


@router.get("/candidates/grouped")
async def candidates_grouped(
    verdict: str = DEFAULT_VERDICTS,
    sort: str = Query("size", pattern="^(size|title|year)$"),
    dir: str = Query("desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Series with at least one matching unit; whole-series delete needs an ended series whose
    every unit is REMOVE."""
    wanted = parse_verdicts(verdict)
    services = services_map(db)
    by_title: dict[int, list[tuple[Unit, Title]]] = {}
    for u, t in load_units(db):
        if t.kind == "series":
            by_title.setdefault(t.id, []).append((u, t))
    groups = []
    for pairs in by_title.values():
        title = pairs[0][1]
        shown = [unit_view(u, t, services) for u, t in pairs if u.verdict in wanted]
        if not shown:
            continue
        shown.sort(key=lambda r: r["season"] or 0)
        groups.append(
            {
                "titleId": title.id,
                "title": title.name,
                "year": title.year,
                "posterUrl": title.poster_url,
                "ended": title.ended,
                "wholeSeriesEligible": title.ended
                and all(u.verdict == Verdict.REMOVE.value for u, _ in pairs),
                "sizeBytes": sum(r["sizeBytes"] for r in shown),
                "units": shown,
            }
        )
    key = {"size": "sizeBytes", "title": "title", "year": "year"}[sort]
    groups.sort(
        key=lambda g: (g[key].casefold() if key == "title" else (g[key] or 0)),
        reverse=(dir == "desc"),
    )
    return groups


def _get_unit(db: Session, unit_id: int) -> tuple[Unit, Title]:
    unit = db.get(Unit, unit_id)
    title = db.get(Title, unit.title_id) if unit else None
    if unit is None or title is None:
        raise HTTPException(404, "Unit not found")
    return unit, title


def _store_evaluation(db: Session, unit: Unit, title: Title) -> None:
    if not unit.local_json or unit.offers_json is None:
        raise HTTPException(409, "Unit has not been evaluated yet")
    ev = scan.evaluate_unit(
        unit,
        local_from_json(unit.local_json),
        [offer_from_json(o) for o in unit.offers_json],
        services_map(db),
        season=unit.season,
        managed=_managed(title),
    )
    unit.verdict = ev.verdict.value
    unit.checks_json = [check_to_json(c) for c in ev.checks]
    unit.reason = ev.reason
    db.commit()


@router.post("/units/{unit_id}/confirm")
async def confirm(unit_id: int, db: Session = Depends(get_db)) -> dict:
    unit, title = _get_unit(db, unit_id)
    if unit.verdict != Verdict.LIKELY.value or not unit.local_json or unit.offers_json is None:
        raise HTTPException(409, "Only 'likely remove' units can be confirmed")
    services = services_map(db)
    local = local_from_json(unit.local_json)
    offers = [offer_from_json(o) for o in unit.offers_json]
    managed = _managed(title)
    plain = evaluate(
        local,
        offers,
        services,
        season=unit.season,
        managed=managed,
        never_suggest=unit.never_suggest,
        user_confirmed=False,
    )
    if plain.verdict != Verdict.LIKELY:
        raise HTTPException(409, "Unit is no longer 'likely remove'; rescan first")
    unit.user_confirmed = True
    unit.confirmed_assumed_json = scan.assumption_basis(plain)
    _store_evaluation(db, unit, title)
    return unit_view(unit, title, services)


class NeverSuggestBody(CamelModel):
    value: bool


@router.post("/units/{unit_id}/never-suggest")
async def never_suggest(
    unit_id: int, body: NeverSuggestBody, db: Session = Depends(get_db)
) -> dict:
    unit, title = _get_unit(db, unit_id)
    unit.never_suggest = body.value
    db.commit()
    if unit.local_json and unit.offers_json is not None:
        _store_evaluation(db, unit, title)
    return unit_view(unit, title, services_map(db))


class DeleteBody(CamelModel):
    unit_ids: list[int] = Field(default_factory=list)
    whole_series: list[int] = Field(default_factory=list)
    add_exclusion: bool | None = None


class OutcomeView(CamelModel):
    unit_id: int | None
    title_id: int
    status: str
    message: str
    freed_bytes: int


@router.post("/delete")
async def delete(
    body: DeleteBody, db: Session = Depends(get_db), http=Depends(get_http)
) -> list[OutcomeView]:
    store = SettingsStore(db)
    clients = deps.build_clients(store, http)
    add_exclusion = (
        body.add_exclusion if body.add_exclusion is not None else load_general(store).add_exclusion
    )
    outcomes = await delete_items(
        get_session,
        clients,
        DeleteRequest(unit_ids=body.unit_ids, whole_series=body.whole_series),
        add_exclusion=add_exclusion,
    )
    return [
        OutcomeView(
            unit_id=o.unit_id,
            title_id=o.title_id,
            status=o.status,
            message=o.message,
            freed_bytes=o.freed_bytes,
        )
        for o in outcomes
    ]
