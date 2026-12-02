import re
from collections.abc import Awaitable
from dataclasses import fields, is_dataclass
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic.alias_generators import to_camel
from sqlalchemy.orm import Session

from sweeparr import scan
from sweeparr.api.dashboard import refresh_tool
from sweeparr.api.deps import get_db, get_http
from sweeparr.api.schemas import CamelModel
from sweeparr.http import UpstreamError
from sweeparr.models import History
from sweeparr.settings_store import SettingsStore
from sweeparr.tools import TOOLS, make_tool
from sweeparr.tools.base import (
    ToolAdapter,
    ToolConfig,
    checked_settings,
    diff_changes,
    flatten,
    format_value,
    get_path,
    invalid_changes,
    load_tool_config,
    needs_confirm,
    normalize_changes,
    save_tool_config,
)

router = APIRouter(prefix="/tools", tags=["tools"])

MASK = "********"
JOB_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
SECRETS = ("api_key", "username", "password")
T = TypeVar("T")


def _view(value: Any) -> Any:
    """Dataclass -> camelCase dict (recursively); plain dicts (tool settings values) are left as-is."""
    if is_dataclass(value) and not isinstance(value, type):
        return {to_camel(f.name): _view(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, list):
        return [_view(v) for v in value]
    return value


def _tool_class(tool_id: str) -> type[ToolAdapter]:
    cls = TOOLS.get(tool_id)
    if cls is None:
        raise HTTPException(404, f"Unknown tool '{tool_id}'")
    return cls


def _adapter(tool_id: str, db: Session, http) -> ToolAdapter:
    _tool_class(tool_id)
    cfg = load_tool_config(SettingsStore(db), tool_id)
    if not cfg.enabled:
        raise HTTPException(409, "Tool is not enabled")
    adapter = make_tool(tool_id, http, cfg)
    if adapter is None:
        raise HTTPException(409, "Tool is not configured")
    return adapter


def _check_job_id(job_id: str) -> None:
    """Job ids end up in tool URLs: only plain names, no path segments."""
    if not JOB_ID.fullmatch(job_id) or ".." in job_id:
        raise HTTPException(422, f"Invalid job id '{job_id}'")


async def _upstream(call: Awaitable[T]) -> T:
    try:
        return await call
    except UpstreamError as exc:
        raise HTTPException(502, str(exc)) from exc


def _record(db: Session, adapter: ToolAdapter, kind: str, actions: list[str], warnings=None) -> None:
    db.add(
        History(
            at=scan._now(),
            title_name=adapter.name,
            source=adapter.tool_id,
            kind=kind,
            actions_json=actions,
            warnings_json=warnings or [],
        )
    )
    db.commit()


@router.get("")
async def list_tools(db: Session = Depends(get_db)) -> list[dict]:
    store = SettingsStore(db)
    out = []
    for tool_id, cls in TOOLS.items():
        cfg = load_tool_config(store, tool_id)
        out.append({"id": tool_id, "name": cls.name, "enabled": cfg.enabled, "configured": bool(cfg.url)})
    return out


class ToolConfigBody(CamelModel):
    url: str | None = None
    api_key: str | None = None
    username: str | None = None
    password: str | None = None
    enabled: bool = False
    ack_yaml_warning: bool | None = None  # None = leave the stored acknowledgement as it is


def _ack_key(tool_id: str) -> str:
    """Remembers that the user saw the 'saving removes config.yml comments' warning."""
    return f"tools.{tool_id}.yaml_warning_ack"


def _config_view(cls: type[ToolAdapter], cfg: ToolConfig, ack: bool) -> dict:
    return {
        "url": cfg.url,
        "apiKey": MASK if cfg.api_key else None,
        "username": MASK if cfg.username else None,
        "password": MASK if cfg.password else None,
        "enabled": cfg.enabled,
        "needsLogin": getattr(cls, "needs_login", False),
        "yamlWarningAck": ack,
    }


@router.get("/{tool_id}/config")
async def get_config(tool_id: str, db: Session = Depends(get_db)) -> dict:
    cls = _tool_class(tool_id)
    store = SettingsStore(db)
    return _config_view(cls, load_tool_config(store, tool_id), store.get(_ack_key(tool_id)) is True)


@router.put("/{tool_id}/config")
async def put_config(
    tool_id: str, body: ToolConfigBody, db: Session = Depends(get_db), http=Depends(get_http)
) -> dict:
    cls = _tool_class(tool_id)
    store = SettingsStore(db)
    existing = load_tool_config(store, tool_id)
    secrets = {}
    for name in SECRETS:
        value = getattr(body, name)
        if value == MASK:
            value = getattr(existing, name)
        secrets[name] = value or None
    cfg = ToolConfig(url=body.url or None, enabled=body.enabled, **secrets)
    save_tool_config(store, tool_id, cfg)
    if body.ack_yaml_warning is not None:
        store.put(_ack_key(tool_id), body.ack_yaml_warning)
    if cfg.enabled:  # the dashboard shows the tool at once, not after the next refresh
        await refresh_tool(http, tool_id)
    return _config_view(cls, load_tool_config(store, tool_id), store.get(_ack_key(tool_id)) is True)


@router.post("/{tool_id}/test")
async def test_tool(tool_id: str, db: Session = Depends(get_db), http=Depends(get_http)) -> dict:
    adapter = _adapter(tool_id, db, http)
    try:
        message = await adapter.test()
    except UpstreamError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - any failure is a failed test, reported to the user
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "message": message or "OK"}


@router.get("/{tool_id}/status")
async def get_status(tool_id: str, db: Session = Depends(get_db), http=Depends(get_http)) -> dict:
    adapter = _adapter(tool_id, db, http)
    return _view(await _upstream(adapter.status()))


async def _action_blocked(
    adapter: ToolAdapter, job_id: str | None, enabled: bool | None, confirmed: list[str]
) -> JSONResponse | None:
    """409 when the tool version is not writable, or when the run/toggle really removes downloads
    or files and its confirm texts were not all sent back (same shape as the settings PUT)."""
    status = await _upstream(adapter.status())
    if not status.writable and getattr(adapter, "safe_across_versions", False) is not True:
        version = status.version or "(unknown version)"
        reason = f"{adapter.name} {version} is not supported by this Sweeparr — use {adapter.name} directly"
        return JSONResponse({"readOnly": reason}, status_code=409)
    texts = await _upstream(adapter.confirm_for_job(job_id, enabled))
    missing = [t for t in texts if t not in confirmed]
    if missing:
        return JSONResponse({"needsConfirm": missing}, status_code=409)
    return None


class RunBody(CamelModel):
    job_id: str | None = None
    confirmed: list[str] = []


@router.post("/{tool_id}/run")
async def run_tool(
    tool_id: str, body: RunBody | None = None, db: Session = Depends(get_db), http=Depends(get_http)
):
    job_id = body.job_id if body else None
    if job_id is not None:
        _check_job_id(job_id)
    adapter = _adapter(tool_id, db, http)
    blocked = await _action_blocked(adapter, job_id, None, body.confirmed if body else [])
    if blocked is not None:
        return blocked
    message = await _upstream(adapter.run(job_id))
    _record(db, adapter, "tool_run", [f"Run now: {job_id or 'all jobs'}"])
    await refresh_tool(http, tool_id)
    return {"message": message}


class JobBody(CamelModel):
    enabled: bool
    confirmed: list[str] = []


@router.post("/{tool_id}/jobs/{job_id}")
async def set_job(
    tool_id: str, job_id: str, body: JobBody, db: Session = Depends(get_db), http=Depends(get_http)
):
    _check_job_id(job_id)
    adapter = _adapter(tool_id, db, http)
    blocked = await _action_blocked(adapter, job_id, body.enabled, body.confirmed)
    if blocked is not None:
        return blocked
    await _upstream(adapter.set_job_enabled(job_id, body.enabled))
    verb = "Enable" if body.enabled else "Disable"
    _record(db, adapter, "tool_toggle", [f"{verb} job: {job_id}"])
    await refresh_tool(http, tool_id)
    return {"ok": True}


@router.get("/{tool_id}/settings")
async def get_settings(tool_id: str, db: Session = Depends(get_db), http=Depends(get_http)) -> dict:
    adapter = _adapter(tool_id, db, http)
    return _view(await _upstream(checked_settings(adapter)))


class SettingsBody(CamelModel):
    changes: dict
    confirmed: list[str] = []


@router.put("/{tool_id}/settings")
async def put_settings(
    tool_id: str, body: SettingsBody, db: Session = Depends(get_db), http=Depends(get_http)
):
    adapter = _adapter(tool_id, db, http)
    current = await _upstream(checked_settings(adapter))
    if not current.writable:
        return JSONResponse({"readOnly": current.reason}, status_code=409)
    changes = normalize_changes(adapter, diff_changes(current.values, body.changes))
    invalid = invalid_changes(adapter, changes)
    if invalid:
        raise HTTPException(422, f"Changes don't match {adapter.name} settings: {', '.join(invalid)}")
    missing = [t for t in needs_confirm(adapter, changes) if t not in body.confirmed]
    if missing:
        return JSONResponse({"needsConfirm": missing}, status_code=409)
    if not changes:
        return {"values": current.values, "mismatches": []}
    # described before saving: an adapter may update the dict it returned from get_settings
    actions = [
        f"Settings: {path} {format_value(get_path(current.values, path))} → {format_value(new)}"
        for path, new in flatten(changes).items()
    ]
    saved = await _upstream(adapter.put_settings(changes))
    warnings = [f"{path}: {adapter.name} stored a different value" for path in saved.mismatches]
    _record(db, adapter, "tool_settings", actions, warnings)
    return _view(saved)
