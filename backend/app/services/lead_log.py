"""The Activity log: short plain-language lines about what the lead machinery just did. Best effort: a failed log line never fails real work.
Never put a key, token or full phone number in a message."""
from __future__ import annotations

import logging
import threading

from sqlalchemy import func

from ..config import env
from ..db import session_scope
from ..models import LeadLog

KEEP = 3000
_n = 0
_lock = threading.Lock()


def safe(text: str, limit: int = 240) -> str:
    """An error message with any configured secret blanked out, cut to a sensible length."""
    e = env()
    t = str(text)
    for secret in (e.gemini_api_key, e.dualhook_api_key, e.r2_secret_access_key, e.r2_access_key_id, *(k for _, k in e.jina_keys)):
        if secret and len(secret) > 6:
            t = t.replace(secret, "***")
    return " ".join(t.split())[:limit]


def log(kind: str, message: str, level: str = "info", ref: str = "") -> None:
    global _n
    try:
        with session_scope() as db:
            db.add(LeadLog(kind=kind, level=level, message=message[:600], ref=ref))
        with _lock:
            _n += 1
            prune = _n % 100 == 0
        if prune:
            with session_scope() as db:
                top = db.query(func.max(LeadLog.id)).scalar() or 0
                if top > KEEP:
                    db.query(LeadLog).filter(LeadLog.id <= top - KEEP).delete()
    except Exception:  # noqa: BLE001
        logging.getLogger("plotwise").warning("could not write a lead log line: %s", message[:100], exc_info=True)
