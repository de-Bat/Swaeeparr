import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from sweeparr import auth
from sweeparr.api import candidates, dashboard, duplicates, history, library, settings, system, tools, widget
from sweeparr.db import get_session, init_db
from sweeparr.paths import config_dir
from sweeparr.scheduler import start_scheduler, stop_scheduler
from sweeparr.settings_store import SettingsStore, seed_services

API_PREFIX = "/api/v1"
DEFAULT_STATIC_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def static_dir() -> Path:
    """Built SPA location: SWEEPARR_STATIC_DIR, default <repo>/frontend/dist."""
    return Path(os.environ.get("SWEEPARR_STATIC_DIR", DEFAULT_STATIC_DIR))


def mount_spa(app: FastAPI, directory: Path) -> None:
    """Serve built assets and fall back to index.html for any non-API GET path."""
    index = directory / "index.html"
    assets = directory / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")
    root = directory.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        candidate = (directory / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)


def create_app(config_path: Path | None = None, static_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        directory = config_path if config_path is not None else config_dir()
        directory.mkdir(parents=True, exist_ok=True)
        added_columns = init_db(directory / "sweeparr.db")
        with get_session() as session:
            seed_services(session, added_columns)
            auth.ensure_auth_settings(SettingsStore(session))
        app.state.http = httpx.AsyncClient(timeout=30.0)
        start_scheduler(app)
        try:
            yield
        finally:
            stop_scheduler(app)
            task = getattr(app.state, "scan_task", None)
            if task is not None and not task.done():
                task.cancel()
            await app.state.http.aclose()

    app = FastAPI(title="Sweeparr", lifespan=lifespan)
    app.state.scan_task = None
    app.state.on_general_saved = None
    app.state.next_scan_run = None

    api = APIRouter(prefix=API_PREFIX)
    api.include_router(system.router)  # /system/status is open
    api.include_router(auth.router)  # state/login/setup/logout are open
    protected = APIRouter(dependencies=[Depends(auth.require_auth)])
    for module in (candidates, dashboard, duplicates, library, history, settings, tools, widget):
        protected.include_router(module.router)
    protected.include_router(system.tasks_router)
    api.include_router(protected)
    app.include_router(api)
    spa_dir = static_path if static_path is not None else static_dir()
    if (spa_dir / "index.html").is_file():
        mount_spa(app, spa_dir)
    return app

