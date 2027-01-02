"""Public links to the two Excels: the lead sheet and the final one.

Each Excel can be read in the browser (the website's /view/<token> page asks for `/view` here) or downloaded, with the same link key.
A link opens without signing in, so its address is a long random one nobody can guess. Making a new link stops the old one, and a
link can be turned off. Whoever has a link sees everything in that file, phone numbers and names included.
"""
from __future__ import annotations

import gzip
import json
import secrets
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db, session_scope
from ..models import Lead, ShareLink, now
from ..services import final_excel, lead_doubles, leads_excel
from ..settings_schema import effective
from .leads import SHEET_MIME, _query as all_leads

public = APIRouter(prefix="/api/public", tags=["share"])
private = APIRouter(prefix="/api/share", tags=["share"])

GONE = "This link does not work any more. Ask for a new one."
TITLES = {"leads": "Leads", "final": "Final analysis"}
FILES = {"leads": "PlotWise-leads.xlsx", "final": "PlotWise-final.xlsx"}
PRIVATE_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
KEEP_S = 60  # an open link must not make the server rebuild a big file on every hit
_built: dict[str, tuple[float, bytes]] = {}
_pages: dict[str, tuple[float, bytes]] = {}  # the same file as rows for the browser, compressed
_locks = {k: threading.Lock() for k in FILES}


def _leads_xlsx() -> bytes:
    with session_scope() as db:
        return leads_excel.build(all_leads(db, None, None, None, None, False).all(), int(effective(db)["leads.repeat_min"]), lead_doubles.of_all(db))


def _file(kind: str) -> bytes:
    with _locks[kind]:
        at, data = _built.get(kind, (0.0, b""))
        if not data or time.monotonic() - at > KEEP_S:
            data = _leads_xlsx() if kind == "leads" else final_excel.build()
            _built[kind] = (time.monotonic(), data)
        return data


def _page(kind: str) -> bytes:
    _file(kind)
    with _locks[kind]:
        at, data = _built[kind]
        if kind not in _pages or _pages[kind][0] != at:
            body = {"kind": kind, "title": TITLES[kind], "file": FILES[kind], "at": now().isoformat(), **leads_excel.preview_workbook(data)}
            _pages[kind] = (at, gzip.compress(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(), 6))
        return _pages[kind][1]


def _view(kind: str, request: Request) -> Response:
    body, headers = _page(kind), dict(PRIVATE_HEADERS, Vary="Accept-Encoding")
    if "gzip" in request.headers.get("accept-encoding", ""):
        headers["Content-Encoding"] = "gzip"
    else:
        body = gzip.decompress(body)
    return Response(body, media_type="application/json", headers=headers)


def _new(kind: str, db: Session) -> ShareLink:
    r = db.get(ShareLink, kind)
    if r is None:
        r = ShareLink(kind=kind)
        db.add(r)
    r.token, r.enabled, r.created_at = secrets.token_urlsafe(24), True, now()
    db.commit()
    return r


def _out(r: ShareLink) -> dict:
    on = bool(r.enabled and r.token)
    return {"kind": r.kind, "enabled": r.enabled, "path": f"/api/public/{r.token}/{FILES[r.kind]}" if on else "", "view": f"/view/{r.token}" if on else "",
            "created_at": r.created_at.isoformat()}


def _check(kind: str) -> None:
    if kind not in FILES:
        raise HTTPException(404, "No such file")


@private.get("")
def links(db: Session = Depends(get_db)):
    """Both links. Each one is made the first time it is asked for; one that was turned off stays off."""
    return {"links": [_out(db.get(ShareLink, k) or _new(k, db)) for k in FILES],
            "leads": db.query(Lead).filter(Lead.archived.is_(False)).count(), "analysed": len(final_excel.analysed(db))}


@private.get("/{kind}/view")
def view(kind: str, request: Request):
    """The Excel as rows, for reading it inside the app (works with the public link turned off)."""
    _check(kind)
    return _view(kind, request)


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


def _by_token(token: str, db: Session) -> str:
    r = db.query(ShareLink).filter(ShareLink.token == token, ShareLink.enabled.is_(True)).first() if len(token) >= 24 else None
    db.close()  # building a file can take a few seconds: do not hold a connection meanwhile
    if r is None:
        raise HTTPException(404, GONE)
    return r.kind


@public.get("/{token}/view")
def public_view(token: str, request: Request, db: Session = Depends(get_db)):
    return _view(_by_token(token, db), request)


@public.get("/{token}/{name}")
def download(token: str, name: str, db: Session = Depends(get_db)):
    kind = _by_token(token, db)
    if name != FILES[kind]:
        raise HTTPException(404, GONE)
    return Response(_file(kind), media_type=SHEET_MIME, headers={"Content-Disposition": f'attachment; filename="{FILES[kind]}"', **PRIVATE_HEADERS})
