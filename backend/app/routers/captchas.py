from __future__ import annotations

import base64

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Analysis, CaptchaRequest
from ..services.captcha import broker

router = APIRouter(prefix="/api/captchas", tags=["captchas"])


class Solve(BaseModel):
    text: str


@router.get("")
def pending(db: Session = Depends(get_db)):
    live = broker.pending_ids()
    items = db.query(CaptchaRequest).filter_by(status="pending").order_by(CaptchaRequest.created_at).all()
    names = {a.id: a.name for a in db.query(Analysis).all()}
    return [
        {"id": c.id, "analysis_id": c.analysis_id, "analysis_name": names.get(c.analysis_id, ""), "label": c.label,
         "attempt": c.attempt, "kind": c.kind, "created_at": c.created_at.isoformat(), "live": c.id in live}
        for c in items
        if c.id in live
    ]


@router.get("/{cid}/image")
def image(cid: str, db: Session = Depends(get_db)):
    c = db.get(CaptchaRequest, cid)
    if not c:
        raise HTTPException(404, "Not found")
    broker.opened(cid)
    return Response(base64.b64decode(c.image_b64), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/{cid}/solve")
def solve(cid: str, body: Solve, db: Session = Depends(get_db)):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Type the characters shown in the image")
    if not broker.resolve(cid, "answer", text):
        c = db.get(CaptchaRequest, cid)
        raise HTTPException(410, "This CAPTCHA was too old. A new one is on its way" if c and c.status == "renewed" else "This CAPTCHA is no longer waiting")
    return {"ok": True}


@router.post("/{cid}/refresh")
def refresh(cid: str):
    if not broker.resolve(cid, "refresh"):
        raise HTTPException(410, "This CAPTCHA is no longer waiting")
    return {"ok": True}


@router.post("/{cid}/skip")
def skip(cid: str):
    if not broker.resolve(cid, "skip"):
        raise HTTPException(410, "This CAPTCHA is no longer waiting")
    return {"ok": True}
