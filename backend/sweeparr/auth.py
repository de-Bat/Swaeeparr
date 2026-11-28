"""Forms login (bcrypt + signed cookie), API key, optional local-address bypass."""

import ipaddress
import secrets

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from itsdangerous import BadSignature, TimestampSigner
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sweeparr.api.deps import get_db
from sweeparr.models import User
from sweeparr.settings_store import SettingsStore

COOKIE = "sweeparr_session"
SESSION_MAX_AGE = 30 * 24 * 3600
_LOCAL_NETS = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "::1/128", "fc00::/7")
]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], hashed.encode())
    except ValueError:
        return False


def ensure_auth_settings(store: SettingsStore) -> None:
    if not store.get("auth.api_key"):
        store.put("auth.api_key", secrets.token_hex(16))
    if not store.get("auth.secret"):
        store.put("auth.secret", secrets.token_hex(32))
    if store.get("auth.method") is None:
        store.put("auth.method", "forms")
    if store.get("auth.local_bypass") is None:
        store.put("auth.local_bypass", False)


def is_local(host: str | None) -> bool:
    if not host:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(ip in net for net in _LOCAL_NETS)


def _signer(store: SettingsStore) -> TimestampSigner:
    return TimestampSigner(store.get("auth.secret"))


def _session_user(request: Request, store: SettingsStore, db: Session) -> bool:
    raw = request.cookies.get(COOKIE)
    if not raw:
        return False
    try:
        uid = int(_signer(store).unsign(raw, max_age=SESSION_MAX_AGE))
    except (BadSignature, ValueError):
        return False
    return db.get(User, uid) is not None


def is_authenticated(request: Request, db: Session) -> bool:
    store = SettingsStore(db)
    key = store.get("auth.api_key")
    supplied = request.headers.get("X-Api-Key") or request.query_params.get("apikey")
    if supplied and key and secrets.compare_digest(supplied, key):
        return True
    if _session_user(request, store, db):
        return True
    if store.get("auth.method") == "none":
        return True
    if store.get("auth.local_bypass") is True:
        return is_local(request.client.host if request.client else None)
    return False


async def require_auth(request: Request, db: Session = Depends(get_db)) -> None:
    if not is_authenticated(request, db):
        raise HTTPException(401, "Unauthorized")


class Credentials(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


def _set_cookie(response: Response, store: SettingsStore, user_id: int) -> None:
    value = _signer(store).sign(str(user_id)).decode()
    response.set_cookie(
        COOKIE, value, max_age=SESSION_MAX_AGE, httponly=True, samesite="lax", path="/"
    )


router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/state")
async def state(request: Request, db: Session = Depends(get_db)) -> dict:
    users = db.scalar(select(func.count()).select_from(User))
    return {
        "needsSetup": users == 0,
        "authenticated": is_authenticated(request, db),
        "method": SettingsStore(db).get("auth.method", "forms"),
    }


@router.post("/setup")
async def setup(body: Credentials, response: Response, db: Session = Depends(get_db)) -> dict:
    if db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(409, "Already set up")
    user = User(username=body.username, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    _set_cookie(response, SettingsStore(db), user.id)
    return {"ok": True}


@router.post("/login")
async def login(body: Credentials, response: Response, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid username or password")
    _set_cookie(response, SettingsStore(db), user.id)
    return {"ok": True}


@router.post("/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
