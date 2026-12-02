"""Dashboard: Sweeparr totals + external tool status (cached by the refresh job) + combined items."""

import asyncio
from dataclasses import asdict
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from pydantic.alias_generators import to_camel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sweeparr import scan
from sweeparr.api.candidates import load_units, services_map, unit_view
from sweeparr.api.deps import get_db
from sweeparr.api.duplicates import duplicate_groups
from sweeparr.api.system import SCAN_KEY, TOOLS_KEY, _now_iso, summarize
from sweeparr.db import get_session
from sweeparr.domain import Verdict
from sweeparr.duplicates import copy_groups, group_key, radarr_freed_bytes
from sweeparr.models import History, Unit
from sweeparr.settings_store import SettingsStore
from sweeparr.tools import TOOLS, make_tool
from sweeparr.tools.base import load_tool_config

router = APIRouter(tags=["dashboard"])

SUMMARY_HOURS = 168
STREAMING = "streaming"
DUPLICATES = "duplicates"


def _tool_key(tool_id: str) -> str:
    return f"tool_status.{tool_id}"


def _camel(value):
    """snake_case dataclass dict -> camelCase, recursively (matches the tools API views)."""
    if isinstance(value, dict):
        return {to_camel(k): _camel(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_camel(v) for v in value]
    return value


async def _refresh_one(tool_id: str, http, cfg) -> dict:
    adapter = make_tool(tool_id, http, cfg)
    if adapter is None:
        return {"error": "Tool is not configured"}
    try:
        status = await adapter.status()
        summary = await adapter.summary(SUMMARY_HOURS)
        return {"status": asdict(status), "summary": asdict(summary)}
    except Exception as exc:  # noqa: BLE001 - one broken tool must never affect the others
        return {"error": str(exc) or type(exc).__name__}


async def refresh_tool(http, tool_id: str) -> None:
    """Fetch and cache one tool's status + 7-day summary (nothing for a disabled tool)."""
    with get_session() as session:
        cfg = load_tool_config(SettingsStore(session), tool_id)
    if not cfg.enabled:
        return
    result = await _refresh_one(tool_id, http, cfg)
    with get_session() as session:
        SettingsStore(session).put(_tool_key(tool_id), {"at": _now_iso(), **result})


async def refresh_tools(app) -> None:
    """Refresh every registered tool (refresh_tool skips disabled ones) and record the run."""
    await asyncio.gather(*(refresh_tool(app.state.http, tool_id) for tool_id in TOOLS))
    with get_session() as session:
        SettingsStore(session).put(TOOLS_KEY, {"lastRun": _now_iso()})


def freed_30d_bytes(db: Session) -> int:
    since = scan._now() - timedelta(days=30)
    return int(
        db.scalar(
            select(func.coalesce(func.sum(History.size_bytes), 0)).where(
                History.source == "sweeparr", History.at >= since
            )
        )
        or 0
    )


def _deletable_bytes(group: dict) -> int:
    return sum(c["sizeBytes"] for c in group["copies"] if c["deletable"])


def _sources(unit: Unit) -> list[str]:
    return list(unit.rules_json) if unit.rules_json is not None else [STREAMING]


def build_dashboard_data(db: Session) -> dict:
    """Sweeparr's own numbers and combined item list (units + duplicate groups, one row per title)."""
    services = services_map(db)
    units = [(u, t) for u, t in load_units(db) if u.verdict in (Verdict.REMOVE.value, Verdict.LIKELY.value)]
    groups = duplicate_groups(db)
    groups_by_title = {g["titleId"]: g for g in groups}

    copies = copy_groups(db)

    def total(verdict: Verdict) -> tuple[int, int]:
        """(bytes the arr delete frees, unit count). A movie with extra copies frees only Radarr's
        file, once per movie even when several Jellyfin items of it are candidates."""
        size, count, seen = 0, 0, set()
        for u, t in units:
            if u.verdict != verdict.value:
                continue
            count += 1
            if t.kind != "movie":
                size += u.size_bytes
                continue
            key = group_key(t)
            group = copies.get(key, [])
            if len(group) >= 2 and any(c.tracked for c in group):
                if key in seen:
                    continue
                seen.add(key)
            size += radarr_freed_bytes(u.size_bytes, group)
        return size, count

    remove_bytes, remove_count = total(Verdict.REMOVE)
    likely_bytes, likely_count = total(Verdict.LIKELY)
    # extra copies are not freed by the arr delete, so they never double count with it
    duplicates_bytes = sum(_deletable_bytes(g) for g in groups)

    items, merged = [], set()
    for u, t in units:
        row = {**unit_view(u, t, services), "sources": _sources(u)}
        group = groups_by_title.get(t.id)
        if group is not None and t.id not in merged:
            merged.add(t.id)  # a title is one row: later units of it stay separate, never summed
            row["sources"].append(DUPLICATES)
            row["sizeBytes"] = max(row["sizeBytes"], group["reclaimableBytes"])
        items.append(row)
    for g in groups:
        if any(r["titleId"] == g["titleId"] for r in items):
            continue
        items.append(
            {
                "titleId": g["titleId"],
                "kind": "movie",
                "title": g["title"],
                "year": g["year"],
                "season": None,
                "posterUrl": g["posterUrl"],
                "sizeBytes": g["reclaimableBytes"],
                "badges": g["badges"],
                "verdict": None,
                "sources": [DUPLICATES],
            }
        )
    items.sort(key=lambda r: r["sizeBytes"], reverse=True)

    scan_state = SettingsStore(db).get(SCAN_KEY) or {}
    return {
        "totals": {
            "reclaimableBytes": remove_bytes,
            "likelyBytes": likely_bytes,
            "duplicatesBytes": duplicates_bytes,
            "freed30dBytes": freed_30d_bytes(db),
        },
        "sweeparr": {
            "removeCount": remove_count,
            "removeBytes": remove_bytes,
            "likelyCount": likely_count,
            "likelyBytes": likely_bytes,
            "duplicateGroups": len(groups),
            "duplicatesBytes": duplicates_bytes,
            "lastScan": scan_state.get("lastRun"),
            "lastResult": summarize(scan_state["result"]) if scan_state.get("result") else None,
        },
        "items": items,
    }


def tool_rows(db: Session) -> list[dict]:
    store = SettingsStore(db)
    rows = []
    for tool_id, cls in TOOLS.items():
        if not load_tool_config(store, tool_id).enabled:
            continue
        cached = store.get(_tool_key(tool_id)) or {}
        rows.append(
            {
                "id": tool_id,
                "name": cls.name,
                "at": cached.get("at"),
                "status": _camel(cached.get("status")),
                "summary": _camel(cached.get("summary")),
                "error": cached.get("error"),
            }
        )
    return rows


def dashboard(db: Session) -> dict:
    return {**build_dashboard_data(db), "tools": tool_rows(db)}


@router.get("/dashboard")
async def get_dashboard(db: Session = Depends(get_db)) -> dict:
    return dashboard(db)


@router.post("/dashboard/refresh")
async def refresh_dashboard(request: Request, db: Session = Depends(get_db)) -> dict:
    await refresh_tools(request.app)
    db.expire_all()
    return dashboard(db)
