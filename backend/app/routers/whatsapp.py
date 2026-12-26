"""WhatsApp receiver (Phase 1): Meta's webhook, stored raw and answered fast. Read-only: nothing here sends a message.

Two routers:
  public  - the webhook. Meta and the provider cannot sign in, so it is NOT behind the shared login; its secret URL
            segment (WA_WEBHOOK_KEY) and Meta's verify token (WA_VERIFY_TOKEN) protect it instead.
  private - status and replay, behind the normal login.

Works with Meta's standard webhook format, so a different provider (or Meta directly) can be swapped in by changing
only the URL the provider posts to.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import env
from ..db import SessionLocal, get_db
from ..models import WaContact, WaMessage, WebhookEvent
from ..services import wa_parse
from ..services.media_store import get_store

public = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])
private = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

MAX_BODY = 12 * 1024 * 1024  # Meta's bodies are a few MB at most (history chunks)


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


def _check_key(key: str) -> None:
    configured = env().wa_webhook_key
    if not configured:
        raise HTTPException(503, "WhatsApp webhook is not configured (WA_WEBHOOK_KEY is empty)")
    if not _same(key, configured):
        raise HTTPException(404, "Not found")  # do not reveal that the route exists


# The trailing-slash twin matters: Meta does not follow redirects, and FastAPI would redirect "/webhook/KEY/".
@public.get("/webhook/{key}/", include_in_schema=False)
@public.get("/webhook/{key}")
def verify(key: str, request: Request):
    """Meta's subscription check: echo hub.challenge as plain text, only when the verify token matches."""
    _check_key(key)
    q = request.query_params
    token = env().wa_verify_token
    if q.get("hub.mode") != "subscribe" or not _same(q.get("hub.verify_token", ""), token):
        raise HTTPException(403, "Verify token does not match")
    challenge = q.get("hub.challenge", "")
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", challenge):
        raise HTTPException(400, "Bad challenge")
    return PlainTextResponse(challenge)


def _store(raw: str) -> int:
    with SessionLocal() as db:
        ev = WebhookEvent(raw=raw, fields=wa_parse.fields_of(raw))
        db.add(ev)
        db.commit()
        return ev.id


@public.post("/webhook/{key}/", include_in_schema=False)
@public.post("/webhook/{key}")
async def receive(key: str, request: Request, bg: BackgroundTasks):
    """Store the body untouched and answer 200 at once; parsing happens after the response."""
    _check_key(key)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)
    body = await request.body()
    if len(body) > MAX_BODY:
        return JSONResponse({"ok": False, "error": "too large"}, status_code=413)
    secret = env().wa_app_secret
    if secret:  # only when the provider signs with an app secret we hold
        got = request.headers.get("x-hub-signature-256", "")
        want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not _same(got, want):
            raise HTTPException(403, "Bad signature")
    event_id = await run_in_threadpool(_store, body.decode("utf-8", errors="replace"))
    bg.add_task(wa_parse.ingest, event_id)
    return {"ok": True}


# ------------------------------------------------------------------ private (login required)
_PROGRESS = re.compile(r"history phase=(\S+) chunk=(\S+) progress=(\d+)")


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


@private.get("/status")
def status(db: Session = Depends(get_db)) -> dict[str, Any]:
    e = env()
    events = db.query(func.count(WebhookEvent.id)).scalar() or 0
    last = db.query(func.max(WebhookEvent.received_at)).scalar()
    by_field: dict[str, int] = {}
    for (f,) in db.query(WebhookEvent.fields).all():
        for name in filter(None, f.split(",")):
            by_field[name] = by_field.get(name, 0) + 1
    hist = db.query(WebhookEvent.note).filter(WebhookEvent.fields.like("%history%")).all()
    progress = [int(m.group(3)) for (n,) in hist for m in _PROGRESS.finditer(n or "")]
    declined = any("history declined" in (n or "") for (n,) in hist)
    acct = db.query(WebhookEvent).filter(WebhookEvent.fields.like("%account_update%")).order_by(WebhookEvent.id.desc()).first()
    msgs = dict(db.query(WaMessage.source, func.count(WaMessage.id)).group_by(WaMessage.source).all())
    return {
        "configured": {"verify_token": bool(e.wa_verify_token), "webhook_key": bool(e.wa_webhook_key),
                       "app_secret": bool(e.wa_app_secret), "business_number": bool(e.wa_business_number)},
        "webhook_path": "/api/whatsapp/webhook/{WA_WEBHOOK_KEY}",
        "events": {"total": events, "last_at": _iso(last), "by_field": by_field,
                   "unparsed": db.query(func.count(WebhookEvent.id)).filter(WebhookEvent.parsed.is_(False)).scalar() or 0,
                   "errors": db.query(func.count(WebhookEvent.id)).filter(WebhookEvent.error != "").scalar() or 0},
        "messages": {"total": sum(msgs.values()), "by_source": msgs},
        "contacts": db.query(func.count(WaContact.wa_id)).scalar() or 0,
        "history": {"chunks": len(progress), "latest_progress": max(progress) if progress else None,
                    "complete": bool(progress) and max(progress) >= 100, "declined": declined},
        "last_account_update": {"at": _iso(acct.received_at), "note": acct.note} if acct else None,
    }


@private.post("/reprocess")
def reprocess(db: Session = Depends(get_db)):
    """Replay every stored body through the parser (after a parser fix). Already stored messages are skipped."""
    return wa_parse.reprocess_all(db)


@private.get("/media/{message_id}")
def media(message_id: str, db: Session = Depends(get_db)):
    """Open a downloaded photo / voice note / PDF: a 5-minute signed link to the private bucket. Needs the login (token allowed on GET)."""
    m = db.get(WaMessage, message_id)
    if m is None or m.media_status != "ok" or not m.media_key:
        raise HTTPException(404, "No file is stored for this message")
    store = get_store()
    if store is None:
        raise HTTPException(503, "Media storage is not set up on the server")
    name = (m.text or "").strip() if m.type == "document" else ""
    url = store.url(m.media_key, 300, filename=name.replace('"', ""), content_type=m.media_mime)
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
