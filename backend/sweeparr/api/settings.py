import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from sweeparr.api import deps
from sweeparr.api.deps import CONNECTION_NAMES, get_db, get_http
from sweeparr.api.schemas import (
    CamelModel,
    GeneralSettings,
    PathMapping,
    load_general,
    save_general,
)
from sweeparr.domain import Connection
from sweeparr.http import UpstreamError
from sweeparr.media_paths import check_mapping
from sweeparr.models import Service
from sweeparr.settings_store import SettingsStore

router = APIRouter(prefix="/settings", tags=["settings"])

MASK = "********"


class ConnectionBody(CamelModel):
    url: str | None = None
    api_key: str | None = None


def _check_name(name: str) -> None:
    if name not in CONNECTION_NAMES:
        raise HTTPException(404, f"Unknown connection '{name}'")


def _connection_view(conn: Connection | None) -> dict:
    return {
        "url": conn.url if conn else None,
        "apiKey": MASK if conn and conn.api_key else None,
    }


@router.get("/connections/{name}")
async def get_connection(name: str, db: Session = Depends(get_db)) -> dict:
    _check_name(name)
    return _connection_view(SettingsStore(db).connection(name))


@router.put("/connections/{name}")
async def put_connection(name: str, body: ConnectionBody, db: Session = Depends(get_db)) -> dict:
    _check_name(name)
    store = SettingsStore(db)
    existing = store.connection(name)
    api_key = body.api_key
    if api_key == MASK:
        api_key = existing.api_key if existing else None
    store.put(name, {"url": body.url or None, "api_key": api_key or None})
    return _connection_view(store.connection(name))


@router.post("/connections/{name}/test")
async def test_connection(
    name: str, db: Session = Depends(get_db), http=Depends(get_http)
) -> dict:
    _check_name(name)
    store = SettingsStore(db)
    client = deps.make_client(
        name, http, store.connection(name), country=store.get("country", "IL")
    )
    if client is None:
        return {"ok": False, "message": "Not configured"}
    try:
        if name == "tmdb":
            message = f"{len(await client.providers())} providers"
        else:
            message = await client.test()
    except UpstreamError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - any failure is a failed test, reported to the user
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "message": message or "OK"}


class ServiceView(CamelModel):
    provider_id: str
    name: str
    subscribed: bool
    hebrew_default: str
    uhd_implies_hdr: bool
    show_badge: bool


@router.get("/services")
async def get_services(db: Session = Depends(get_db)) -> list[ServiceView]:
    return [
        ServiceView(
            provider_id=s.provider_id,
            name=s.name,
            subscribed=s.subscribed,
            hebrew_default=s.hebrew_default,
            uhd_implies_hdr=s.uhd_implies_hdr,
            show_badge=s.show_badge,
        )
        for s in SettingsStore(db).services()
    ]


@router.put("/services")
async def put_services(
    body: list[ServiceView], db: Session = Depends(get_db)
) -> list[ServiceView]:
    rows = {r.provider_id: r for r in db.scalars(select(Service))}
    for item in body:
        row = rows.get(item.provider_id)
        if row is None:
            raise HTTPException(404, f"Unknown service '{item.provider_id}'")
        if item.hebrew_default not in ("yes", "usually", "unknown"):
            raise HTTPException(422, "hebrewDefault must be yes, usually or unknown")
        row.subscribed = item.subscribed
        row.hebrew_default = item.hebrew_default
        row.uhd_implies_hdr = item.uhd_implies_hdr
        row.show_badge = item.show_badge
    db.commit()
    return await get_services(db)


@router.get("/general")
async def get_general(db: Session = Depends(get_db)) -> GeneralSettings:
    return load_general(SettingsStore(db))


@router.put("/general")
async def put_general(
    body: GeneralSettings, request: Request, db: Session = Depends(get_db)
) -> GeneralSettings:
    save_general(SettingsStore(db), body)
    hook = getattr(request.app.state, "on_general_saved", None)
    if hook is not None:
        hook(body)
    return body


@router.post("/general/media-paths/test")
async def test_media_paths(
    body: list[PathMapping] | None = None, db: Session = Depends(get_db)
) -> list[dict]:
    """Check each mapping (the posted draft, else the saved ones) is mounted and writable."""
    mappings = body if body is not None else load_general(SettingsStore(db)).media_path_mappings
    out = []
    for m in mappings:
        problem = check_mapping(m)
        out.append(
            {
                "jellyfinPrefix": m.jellyfin_prefix,
                "localPrefix": m.local_prefix,
                "ok": problem is None,
                "message": problem or "OK",
            }
        )
    return out


@router.get("/general/apikey")
async def get_api_key(db: Session = Depends(get_db)) -> dict:
    return {"apiKey": SettingsStore(db).get("auth.api_key")}


@router.post("/general/apikey/regenerate")
async def regenerate_api_key(db: Session = Depends(get_db)) -> dict:
    key = secrets.token_hex(16)
    SettingsStore(db).put("auth.api_key", key)
    return {"apiKey": key}
