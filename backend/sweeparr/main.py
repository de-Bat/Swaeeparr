from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, FastAPI

from sweeparr import auth
from sweeparr.api import candidates, history, library, settings, system, widget
from sweeparr.db import get_session, init_db
from sweeparr.paths import config_dir
from sweeparr.scheduler import start_scheduler, stop_scheduler
from sweeparr.settings_store import SettingsStore, seed_services

API_PREFIX = "/api/v1"


def create_app(config_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        directory = config_path if config_path is not None else config_dir()
        directory.mkdir(parents=True, exist_ok=True)
        init_db(directory / "sweeparr.db")
        with get_session() as session:
            seed_services(session)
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
    for module in (candidates, library, history, settings, widget):
        protected.include_router(module.router)
    protected.include_router(system.tasks_router)
    api.include_router(protected)
    app.include_router(api)
    return app


app = create_app()
