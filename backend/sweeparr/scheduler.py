"""Nightly scan scheduler (APScheduler 3, AsyncIOScheduler)."""

import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import HTTPException
from tzlocal import get_localzone

from sweeparr.api import deps
from sweeparr.api.dashboard import refresh_tools
from sweeparr.api.schemas import GeneralSettings, load_general
from sweeparr.api.system import SCAN_KEY, TOOLS_JOB_ID, _now_iso, start_scan
from sweeparr.db import get_session
from sweeparr.settings_store import SettingsStore

JOB_ID = "scan"
log = logging.getLogger(__name__)


def get_timezone():
    """`TZ` env if it names a valid zone, else the system local zone."""
    name = os.environ.get("TZ")
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            log.warning("Ignoring invalid TZ %r", name)
    return get_localzone()


def _trigger(scan_time: str, tz) -> CronTrigger:
    hour, minute = scan_time.split(":")
    return CronTrigger(hour=int(hour), minute=int(minute), timezone=tz)


def _record_skipped(reason: str) -> None:
    with get_session() as session:
        SettingsStore(session).put(
            SCAN_KEY, {"lastRun": _now_iso(), "result": {"error": f"Skipped: {reason}"}}
        )


async def run_scheduled_scan(app) -> None:
    """The cron job: build clients and start a scan, or record a skipped result."""
    http: httpx.AsyncClient = app.state.http
    with get_session() as session:
        try:
            clients = deps.build_clients(SettingsStore(session), http)
        except HTTPException as exc:
            clients = None
            reason = str(exc.detail)
    if clients is None:
        _record_skipped(reason)
        return
    start_scan(app, clients)


def start_scheduler(app) -> AsyncIOScheduler:
    """Create and start the scheduler, register the nightly job and the app hooks."""
    with get_session() as session:
        scan_time = load_general(SettingsStore(session)).scan_time
    tz = get_timezone()
    scheduler = AsyncIOScheduler(timezone=tz)
    scheduler.add_job(
        run_scheduled_scan,
        _trigger(scan_time, tz),
        args=[app],
        id=JOB_ID,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=3600,
        replace_existing=True,
    )
    scheduler.add_job(
        refresh_tools,
        IntervalTrigger(minutes=5, timezone=tz),
        args=[app],
        id=TOOLS_JOB_ID,
        next_run_time=datetime.now(tz),  # first refresh at startup, not 5 minutes later
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    scheduler.start()
    app.state.scheduler = scheduler
    app.state.on_general_saved = lambda general: reschedule(app, general.scan_time)
    app.state.next_scan_run = lambda: next_run_iso(scheduler)
    return scheduler


def reschedule(app, scan_time: str) -> None:
    scheduler: AsyncIOScheduler = app.state.scheduler
    scheduler.reschedule_job(JOB_ID, trigger=_trigger(scan_time, scheduler.timezone))


def next_run_iso(scheduler: AsyncIOScheduler) -> str | None:
    job = scheduler.get_job(JOB_ID)
    when: datetime | None = getattr(job, "next_run_time", None)
    return when.isoformat() if when else None


def stop_scheduler(app) -> None:
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler is not None and scheduler.running:
        scheduler.shutdown(wait=False)
