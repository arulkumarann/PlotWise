"""Download received WhatsApp media (photos, voice notes, PDFs) into the private bucket.

Dualhook's received-media ids expire after 7 days, so this runs automatically (every worker pass), not on demand.
Only two GET calls are ever made, both to the media routes:  GET /<media_id>  (details)  and  GET /<media_id>/content  (the file).
The Dualhook key can also SEND messages, so nothing in this file uses any other method or route.
"""
from __future__ import annotations

import hashlib
import mimetypes
from datetime import timedelta
from typing import Any

import httpx

from ..config import env
from ..db import session_scope
from ..models import WaMessage, now
from . import lead_log
from .media_store import Store, get_store

BASE = "https://api.dualhook.com/v25.0"
EXPIRES_AFTER = timedelta(days=7)  # Dualhook keeps a received media id for 7 days
GIVE_UP_AFTER_TRIES = 8
EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a",
       "audio/aac": ".aac", "audio/amr": ".amr", "application/pdf": ".pdf"}


class AuthError(RuntimeError):
    """Dualhook refused the key: stop the whole run, do not try every file."""


def _ext(mime: str, name: str = "") -> str:
    m = (mime or "").split(";")[0].strip().lower()
    return EXT.get(m) or mimetypes.guess_extension(m) or (("." + name.rsplit(".", 1)[-1][:6]) if "." in name else ".bin")


def make_client() -> httpx.Client:
    return httpx.Client(timeout=30.0, follow_redirects=True, headers={"Authorization": f"Bearer {env().dualhook_api_key}"})


def fetch(client: httpx.Client, media_id: str, max_bytes: int) -> tuple[bytes, str]:
    """(file bytes, mime). Raises LookupError for an id that is gone, AuthError for a refused key, RuntimeError for anything retryable."""
    def get(path: str) -> httpx.Response:
        r = client.get(f"{BASE}/{media_id}{path}")
        if r.status_code in (401, 403):
            raise AuthError(f"Dualhook refused the key ({r.status_code})")
        if r.status_code in (400, 404, 410):
            raise LookupError(f"The media is no longer available ({r.status_code})")
        if r.status_code >= 400:
            raise RuntimeError(f"Dualhook answered {r.status_code}")
        return r

    meta = get("")
    info: dict[str, Any] = meta.json() if "json" in meta.headers.get("content-type", "") else {}
    size = int(info.get("file_size") or 0)
    if size > max_bytes:
        raise ValueError(f"File is {size // 1024 // 1024} MB, over the {max_bytes // 1024 // 1024} MB limit")
    body = get("/content")
    data = body.content
    if len(data) > max_bytes:
        raise ValueError(f"File is {len(data) // 1024 // 1024} MB, over the {max_bytes // 1024 // 1024} MB limit")
    want = str(info.get("sha256") or "")
    if want and len(want) == 64 and hashlib.sha256(data).hexdigest() != want:
        raise RuntimeError("The downloaded file did not match its checksum")
    return data, str(info.get("mime_type") or body.headers.get("content-type") or "")


def counts() -> dict[str, Any]:
    from sqlalchemy import func

    with session_scope() as db:
        by = dict(db.query(WaMessage.media_status, func.count(WaMessage.id)).group_by(WaMessage.media_status).all())
    return {"configured": bool(env().has_media_store and env().dualhook_api_key), "pending": by.get("pending", 0), "ok": by.get("ok", 0),
            "expired": by.get("expired", 0), "failed": by.get("failed", 0), "placeholder": by.get("placeholder", 0)}


def download_pending(limit: int = 25, client: httpx.Client | None = None, store: Store | None = None) -> dict[str, int]:
    e = env()
    out = {"ok": 0, "expired": 0, "failed": 0, "retry": 0}
    store = store or get_store()
    if store is None or not e.dualhook_api_key:
        return out
    own = client is None
    client = client or make_client()
    auth_msg = ""
    try:
        with session_scope() as db:
            ids = [m.id for m in db.query(WaMessage).filter_by(media_status="pending").order_by(WaMessage.created_at).limit(limit).all()]
        for mid in ids:
            with session_scope() as db:
                m = db.get(WaMessage, mid)
                if m is None or m.media_status != "pending" or not m.media_id:
                    continue
                if now() - max(m.created_at, m.ts) > EXPIRES_AFTER:
                    m.media_status, m.media_error = "expired", "Not downloaded within 7 days"
                    out["expired"] += 1
                    continue
                try:
                    data, mime = fetch(client, m.media_id, e.media_max_mb * 1024 * 1024)
                except AuthError as err:
                    m.media_error = str(err)[:300]
                    out["retry"] += 1
                    auth_msg = str(err)
                    break
                except LookupError as err:
                    m.media_status, m.media_error = "expired", str(err)[:300]
                    out["expired"] += 1
                    continue
                except ValueError as err:  # too big: will never fit
                    m.media_status, m.media_error = "failed", str(err)[:300]
                    out["failed"] += 1
                    continue
                except Exception as err:  # noqa: BLE001 - network or server trouble: try again next pass
                    m.media_tries = (m.media_tries or 0) + 1
                    m.media_error = f"{type(err).__name__}: {str(err)[:200]}"
                    if m.media_tries >= GIVE_UP_AFTER_TRIES:
                        m.media_status = "failed"
                        out["failed"] += 1
                    else:
                        out["retry"] += 1
                    continue
                mime = (m.media_mime or mime or "application/octet-stream").split(";")[0]
                key = f"wa/{m.contact}/{m.created_at:%Y/%m}/{m.id}{_ext(mime, m.text)}"
                try:
                    store.put(key, data, mime)
                except Exception as err:  # noqa: BLE001
                    m.media_tries = (m.media_tries or 0) + 1
                    m.media_error = f"Storing failed: {type(err).__name__}: {str(err)[:200]}"
                    out["retry"] += 1
                    continue
                m.media_status, m.media_key, m.media_bytes, m.media_error = "ok", key, len(data), ""
                m.media_sha256, m.media_mime = hashlib.sha256(data).hexdigest(), mime
                out["ok"] += 1
        if auth_msg:
            lead_log.log("media", f"{auth_msg}. Check DUALHOOK_API_KEY in the server .env", "error")
        if out["ok"] or out["failed"] or out["expired"]:
            lead_log.log("media", f"Media: {out['ok']} saved to the bucket, {out['expired']} expired, {out['failed']} failed, {out['retry']} to retry",
                         "ok" if out["ok"] and not out["failed"] else "warn")
        return out
    finally:
        if own:
            client.close()
