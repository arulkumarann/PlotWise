"""Turn stored Meta webhook bodies into messages and contacts.

Works on Meta's standard Cloud API / coexistence format (entry[].changes[].field + value), so any provider that forwards
the raw Meta webhooks can be swapped in. Everything here only READS: there is no code anywhere that sends a message.

Fields handled: messages, history, smb_message_echoes, smb_app_state_sync, account_update.
Parsing is idempotent: every message has a unique key (the wamid), so a re-delivery or a replay adds nothing twice.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..config import env
from ..models import WaContact, WaMessage, WebhookEvent, now

HANDLED = ("messages", "history", "smb_message_echoes", "smb_app_state_sync", "account_update")
MEDIA_TYPES = ("image", "audio", "video", "document", "sticker")
FETCH_TYPES = ("image", "audio", "document")  # what we download; videos and stickers are too big / not useful
MEDIA_DAYS = 14  # Meta only lets media from the last 14 days be fetched


def digits(s: Any) -> str:
    return re.sub(r"\D", "", str(s or ""))


def to_dt(ts: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OverflowError, OSError):
        return now()


def _content(msg: dict[str, Any]) -> dict[str, Any]:
    """type, text, media and location of one message in Meta's shape."""
    t = str(msg.get("type") or "text")
    out: dict[str, Any] = {"type": t, "text": "", "media_id": "", "media_mime": "", "lat": None, "lon": None, "media_status": "none"}
    if t == "text":
        out["text"] = str((msg.get("text") or {}).get("body") or "")
    elif t in MEDIA_TYPES:
        o = msg.get(t) or {}
        out["media_id"] = str(o.get("id") or "")
        out["media_mime"] = str(o.get("mime_type") or "")
        out["text"] = str(o.get("caption") or o.get("filename") or "")
        out["media_status"] = "pending" if (out["media_id"] and t in FETCH_TYPES) else ("placeholder" if not out["media_id"] else "none")
    elif t == "media_placeholder":
        out["media_status"] = "placeholder"  # history older than 14 days: the item exists but cannot be fetched
    elif t == "location":
        o = msg.get("location") or {}
        out["lat"], out["lon"] = o.get("latitude"), o.get("longitude")
        out["text"] = " ".join(str(x) for x in (o.get("name"), o.get("address")) if x)
    elif t == "contacts":
        bits = []
        for c in msg.get("contacts") or []:
            nm = (c.get("name") or {}).get("formatted_name") or ""
            ph = ", ".join(str(p.get("phone") or "") for p in c.get("phones") or [])
            bits.append(f"{nm} {ph}".strip())
        out["text"] = "Shared contact: " + "; ".join(bits)
    elif t == "button":
        out["text"] = str((msg.get("button") or {}).get("text") or "")
    elif t == "interactive":
        o = msg.get("interactive") or {}
        out["text"] = str((o.get("button_reply") or o.get("list_reply") or {}).get("title") or "")
    return out


def _save_message(db: Session, key: str, contact: str, direction: str, ts: datetime, source: str, msg: dict[str, Any], name: str = "") -> bool:
    if not key or not contact or db.query(WaMessage.id).filter_by(key=key).first():
        return False
    c = _content(msg)
    if c["type"] == "reaction":
        return False
    status = c["media_status"]
    if status == "pending" and ts < now() - timedelta(days=MEDIA_DAYS):
        status = "expired"  # too old to fetch; do not even try
    db.add(WaMessage(key=key, contact=contact, contact_name=name, direction=direction, ts=ts, source=source, type=c["type"],
                     text=c["text"], media_id=c["media_id"], media_mime=c["media_mime"], media_status=status, lat=c["lat"], lon=c["lon"],
                     extract_status="pending" if (c["text"] or c["lat"] is not None or status in ("pending", "ok")) else "skipped"))
    db.flush()  # autoflush is off: make the key visible so a duplicate inside the same body is caught
    return True


def _upsert_contact(db: Session, wa_id: str, profile: str = "", book: str | None = None) -> None:
    wa_id = digits(wa_id)
    if not wa_id:
        return
    row = db.get(WaContact, wa_id)
    if row is None:
        row = WaContact(wa_id=wa_id)
        db.add(row)
        row.profile_name = ""
        row.book_name = ""
    if profile:
        row.profile_name = profile[:200]
    if book is not None:
        row.book_name = book[:200]


def _is_mine(number: Any) -> bool:
    mine = digits(env().wa_business_number)
    return bool(mine) and digits(number) == mine


def parse_event(db: Session, ev: WebhookEvent) -> dict[str, int]:
    """Parse one stored body. Returns counts; raises on a body that is not JSON (the caller records the error)."""
    body = json.loads(ev.raw)
    counts = {"messages": 0, "contacts": 0, "history": 0, "echoes": 0, "other": 0}
    notes: list[str] = []
    for entry in body.get("entry") or []:
        for ch in entry.get("changes") or []:
            field, val = ch.get("field"), ch.get("value") or {}
            if field == "messages":
                names = {digits(c.get("wa_id")): (c.get("profile") or {}).get("name", "") for c in val.get("contacts") or []}
                for wa, nm in names.items():
                    _upsert_contact(db, wa, profile=nm)
                for m in val.get("messages") or []:
                    sender = digits(m.get("from"))
                    direction = "out" if _is_mine(sender) else "in"
                    contact = digits(m.get("to")) if direction == "out" else sender
                    if _save_message(db, m.get("id", ""), contact, direction, to_dt(m.get("timestamp")), "webhook", m, names.get(contact, "")):
                        counts["messages"] += 1
            elif field == "history":
                for h in val.get("history") or []:
                    meta = h.get("metadata") or {}
                    if h.get("errors"):
                        notes.append("history declined/failed: " + "; ".join(str(e.get("message") or e.get("title")) for e in h["errors"]))
                    if meta:
                        notes.append(f"history phase={meta.get('phase')} chunk={meta.get('chunk_order')} progress={meta.get('progress')}")
                    for th in h.get("threads") or []:
                        tid = digits(th.get("id"))
                        for m in th.get("messages") or []:
                            frm = digits(m.get("from"))
                            contact = tid or (digits(m.get("to")) if _is_mine(frm) else frm)
                            direction = "in" if frm == contact else "out"
                            if _save_message(db, m.get("id", ""), contact, direction, to_dt(m.get("timestamp")), "history", m):
                                counts["history"] += 1
            elif field == "smb_message_echoes":
                for m in val.get("message_echoes") or []:
                    contact = digits(m.get("to"))
                    t = m.get("type")
                    if t == "revoke":  # the sender deleted a message on the phone: drop its text
                        orig = db.query(WaMessage).filter_by(key=(m.get("revoke") or {}).get("original_message_id", "")).first()
                        if orig:
                            orig.text, orig.type = "", "revoked"
                        continue
                    if t == "edit":
                        e = m.get("edit") or {}
                        orig = db.query(WaMessage).filter_by(key=e.get("original_message_id", "")).first()
                        new = _content(e.get("message") or {})
                        if orig:
                            orig.text, orig.extract_status = new["text"], "pending"
                        continue
                    if _save_message(db, m.get("id", ""), contact, "out", to_dt(m.get("timestamp")), "echo", m):
                        counts["echoes"] += 1
            elif field == "smb_app_state_sync":
                for s in val.get("state_sync") or []:
                    c = s.get("contact") or {}
                    if s.get("type") == "contact" and c.get("phone_number"):
                        _upsert_contact(db, c["phone_number"], book="" if s.get("action") == "remove" else str(c.get("full_name") or c.get("first_name") or ""))
                        counts["contacts"] += 1
            elif field == "account_update":
                di = val.get("disconnection_info") or {}
                notes.append("account_update " + str(val.get("event") or "") + (f" ({di.get('reason')})" if di.get("reason") else ""))
                counts["other"] += 1
    ev.note = "; ".join(notes)[:2000]
    return counts


def fields_of(raw: str) -> str:
    try:
        body = json.loads(raw)
        return ",".join(sorted({str(c.get("field")) for e in body.get("entry") or [] for c in e.get("changes") or []}))[:200]
    except (ValueError, AttributeError, TypeError):
        return ""


def ingest(event_id: int) -> None:
    """Background job: parse one stored event. A failure is recorded on the event, never raised to Meta."""
    from ..db import session_scope

    with session_scope() as db:
        ev = db.get(WebhookEvent, event_id)
        if ev is None or ev.parsed:
            return
        try:
            parse_event(db, ev)
            ev.parsed, ev.error = True, ""
        except Exception as e:  # noqa: BLE001
            db.rollback()
            ev = db.get(WebhookEvent, event_id)
            if ev is not None:
                ev.error = f"{type(e).__name__}: {e}"[:500]


def reprocess_all(db: Session) -> dict[str, int]:
    """Replay every stored body (after a parser fix). Messages already stored are skipped by their unique key."""
    total = {"events": 0, "errors": 0}
    for ev in db.query(WebhookEvent).order_by(WebhookEvent.id).all():
        total["events"] += 1
        try:
            with db.begin_nested():
                parse_event(db, ev)
                ev.parsed, ev.error = True, ""
        except Exception as e:  # noqa: BLE001
            ev.error = f"{type(e).__name__}: {e}"[:500]
            total["errors"] += 1
    db.commit()
    return total
