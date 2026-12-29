"""Public links to the two Excels: the lead sheet and the final one.

A link opens without signing in, so its address is a long random one nobody can guess. Making a new link stops the old one, and a
link can be turned off. Whoever has a link sees everything in that file, phone numbers and names included.
"""
from __future__ import annotations

import secrets
import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db, session_scope
from ..models import Lead, ShareLink, now
from ..services import final_excel, leads_excel
from ..settings_schema import effective
from .leads import SHEET_MIME, _query as all_leads

public = APIRouter(prefix="/api/public", tags=["share"])
private = APIRouter(prefix="/api/share", tags=["share"])

FILES = {"leads": "PlotWise-leads.xlsx", "final": "PlotWise-final.xlsx"}
KEEP_S = 60  # an open link must not make the server rebuild a big file on every hit
_built: dict[str, tuple[float, bytes]] = {}
_locks = {k: threading.Lock() for k in FILES}


def _leads_xlsx() -> bytes:
    with session_scope() as db:
        return leads_excel.build(all_leads(db, None, None, None, None, False).all(), int(effective(db)["leads.repeat_min"]))


def _file(kind: str) -> bytes:
    with _locks[kind]:
        at, data = _built.get(kind, (0.0, b""))
        if not data or time.monotonic() - at > KEEP_S:
            data = _leads_xlsx() if kind == "leads" else final_excel.build()
            _built[kind] = (time.monotonic(), data)
        return data


def _new(kind: str, db: Session) -> ShareLink:
    r = db.get(ShareLink, kind)
    if r is None:
        r = ShareLink(kind=kind)
        db.add(r)
    r.token, r.enabled, r.created_at = secrets.token_urlsafe(24), True, now()
    db.commit()
    return r


def _out(r: ShareLink) -> dict:
    return {"kind": r.kind, "enabled": r.enabled, "path": f"/api/public/{r.token}/{FILES[r.kind]}" if r.enabled and r.token else "",
            "created_at": r.created_at.isoformat()}


def _check(kind: str) -> None:
    if kind not in FILES:
        raise HTTPException(404, "No such file")


@private.get("")
def links(db: Session = Depends(get_db)):
    """Both links. Each one is made the first time it is asked for; one that was turned off stays off."""
    return {"links": [_out(db.get(ShareLink, k) or _new(k, db)) for k in FILES],
            "leads": db.query(Lead).filter(Lead.archived.is_(False)).count(), "analysed": len(final_excel.analysed(db))}


@private.post("/{kind}")
def renew(kind: str, db: Session = Depends(get_db)):
    """A new address (or turn a link back on). The old address stops working at once."""
    _check(kind)
    return _out(_new(kind, db))


@private.delete("/{kind}")
def turn_off(kind: str, db: Session = Depends(get_db)):
    _check(kind)
    r = db.get(ShareLink, kind) or _new(kind, db)
    r.enabled, r.token = False, ""
    db.commit()
    return _out(r)


@public.get("/{token}/{name}")
def download(token: str, name: str, db: Session = Depends(get_db)):
    r = db.query(ShareLink).filter(ShareLink.token == token, ShareLink.enabled.is_(True)).first() if len(token) >= 24 else None
    if r is None or name != FILES.get(r.kind):
        raise HTTPException(404, "This link does not work any more. Ask for a new one.")
    kind = r.kind
    db.close()  # building can take a few seconds: do not hold a connection meanwhile
    return Response(_file(kind), media_type=SHEET_MIME, headers={
        "Content-Disposition": f'attachment; filename="{FILES[kind]}"',
        "Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
