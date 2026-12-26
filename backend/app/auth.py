"""One shared username and password. Signs a token on login; every protected route checks it.

Off when PLOTWISE_USER / PLOTWISE_PASSWORD are not set (local development and the test suite stay open).
Routes that must stay public (the health check, a provider's webhook) simply do not get `require_auth`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import time
from collections import deque

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .config import env

router = APIRouter(prefix="/api/auth", tags=["auth"])


def enabled() -> bool:
    e = env()
    return bool(e.auth_user and e.auth_password)


def check_startup() -> None:
    """A hosted copy sets PLOTWISE_REQUIRE_AUTH=1: if the login is missing it must not start open to the internet."""
    if env().require_auth and not enabled():
        raise RuntimeError("PLOTWISE_REQUIRE_AUTH is on but PLOTWISE_USER / PLOTWISE_PASSWORD are empty: refusing to start without a login")


def _key() -> bytes:
    e = env()
    # no separate secret needed: it is derived from the password, so changing the password signs everybody out
    return (e.auth_secret or f"plotwise-token:{e.auth_password}").encode()


def _sig(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(user: str) -> str:
    exp = int(time.time()) + int(env().auth_token_days) * 86400
    payload = f"{user}|{exp}"
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + _sig(payload)


def valid_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    body, sig = token.rsplit(".", 1)
    try:
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
        user, exp = payload.split("|", 1)
        return hmac.compare_digest(sig, _sig(payload)) and int(exp) > time.time() and hmac.compare_digest(user, env().auth_user)
    except Exception:  # noqa: BLE001
        return False


def _token_of(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    if request.method == "GET":  # <img>, downloads, new-tab PDFs and EventSource cannot send headers
        return request.query_params.get("token")
    return None


def require_auth(request: Request) -> None:
    if enabled() and not valid_token(_token_of(request)):
        raise HTTPException(401, "Sign in required")


# ------------------------------------------------------------------ login (with a brake on guessing)
_fails: dict[str, deque[float]] = {}
_all_fails: deque[float] = deque()
WINDOW, PER_IP, OVERALL = 300, 6, 40


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")) or "?"


def _recent(q: deque[float], now: float) -> int:
    while q and now - q[0] > WINDOW:
        q.popleft()
    return len(q)


class Login(BaseModel):
    username: str = ""
    password: str = ""


@router.get("/status")
def status(request: Request):
    return {"required": enabled(), "authenticated": (not enabled()) or valid_token(_token_of(request))}


@router.post("/login")
def login(body: Login, request: Request):
    if not enabled():
        return {"token": "", "required": False}
    now, ip = time.time(), _client_ip(request)
    mine = _fails.setdefault(ip, deque())
    if _recent(mine, now) >= PER_IP or _recent(_all_fails, now) >= OVERALL:
        raise HTTPException(429, "Too many wrong attempts. Wait a few minutes and try again.")
    e = env()
    ok = hmac.compare_digest(body.username.encode(), e.auth_user.encode()) & hmac.compare_digest(body.password.encode(), e.auth_password.encode())
    if not ok:
        mine.append(now)
        _all_fails.append(now)
        raise HTTPException(401, "Wrong username or password")
    _fails.pop(ip, None)
    return {"token": make_token(e.auth_user), "required": True}
