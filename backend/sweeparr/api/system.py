import asyncio
from dataclasses import asdict
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from sweeparr import __version__
from sweeparr.api import deps
from sweeparr.api.deps import get_db, get_http
from sweeparr.db import get_session
from sweeparr.scan import Clients, ScanResult, run_scan
from sweeparr.settings_store import SettingsStore

router = APIRouter(prefix="/system", tags=["system"])
SCAN_KEY = "tasks.scan"
TOOLS_KEY = "tasks.tools"
TOOLS_JOB_ID = "tools"


def _tools_job(app):
    scheduler = getattr(app.state, "scheduler", None)
    return scheduler.get_job(TOOLS_JOB_ID) if scheduler is not None else None


def _now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def summarize(result: dict) -> str:
    if result.get("error"):
        return f"Failed: {result['error']}"
    text = f"{result['titles']} titles, {result['units']} units, {result['refreshed']} refreshed"
    return text + (f", {result['failed']} failed" if result["failed"] else "")


def scan_running(app) -> bool:
    task = getattr(app.state, "scan_task", None)
    return task is not None and not task.done()


async def _scan_job(app, clients: Clients) -> None:
    try:
        result = await run_scan(get_session, clients)
    except Exception as exc:  # noqa: BLE001 - a crashed scan is recorded, never propagated
        result = ScanResult(error=f"{type(exc).__name__}: {exc}")
    with get_session() as session:
        SettingsStore(session).put(
            SCAN_KEY, {"lastRun": _now_iso(), "result": asdict(result)}
        )


def start_scan(app, clients: Clients) -> bool:
    """Start a scan task unless one is running. Returns True if started."""
    if scan_running(app):
        return False
    app.state.scan_task = asyncio.create_task(_scan_job(app, clients))
    return True


@router.get("/status")
async def status() -> dict[str, str]:
    return {"appName": "Sweeparr", "version": __version__}


tasks_router = APIRouter(prefix="/system", tags=["system"])


@tasks_router.get("/tasks")
async def tasks(request: Request, db: Session = Depends(get_db)) -> list[dict]:
    last = SettingsStore(db).get(SCAN_KEY) or {}
    next_run = getattr(request.app.state, "next_scan_run", None)
    tools_job = _tools_job(request.app)
    return [
        {
            "name": "Scan library",
            "lastRun": last.get("lastRun"),
            "lastResult": summarize(last["result"]) if last.get("result") else None,
            "nextRun": next_run() if callable(next_run) else None,
            "running": scan_running(request.app),
        },
        {
            "name": "Refresh tools",
            "lastRun": (SettingsStore(db).get(TOOLS_KEY) or {}).get("lastRun"),
            "lastResult": None,
            "nextRun": tools_job.next_run_time.isoformat() if tools_job and tools_job.next_run_time else None,
            "running": False,
        },
    ]


@tasks_router.post("/tasks/tools")
async def refresh_tools_now(request: Request) -> dict:
    from sweeparr.api.dashboard import refresh_tools  # dashboard imports this module

    await refresh_tools(request.app)
    return {"refreshed": True}


@tasks_router.post("/tasks/scan")
async def run_scan_now(
    request: Request, db: Session = Depends(get_db), http=Depends(get_http)
) -> JSONResponse:
    if scan_running(request.app):
        return JSONResponse({"alreadyRunning": True}, status_code=202)
    clients = deps.build_clients(SettingsStore(db), http)
    start_scan(request.app, clients)
    return JSONResponse({"started": True}, status_code=202)
