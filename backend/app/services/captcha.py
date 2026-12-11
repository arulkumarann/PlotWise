"""CAPTCHA queue. Worker threads block here while a person types the answer in the web UI."""
from __future__ import annotations

import base64
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from ..db import session_scope
from ..models import CaptchaRequest, now
from ..progress import emit
from .tnreginet import CaptchaAnswer


@dataclass
class _Slot:
    event: threading.Event = field(default_factory=threading.Event)
    action: str = ""
    text: str = ""


class CaptchaBroker:
    def __init__(self) -> None:
        self._slots: dict[str, _Slot] = {}
        self._lock = threading.Lock()

    # ---- worker side (blocking, called from threads)
    def request(
        self,
        analysis_id: str,
        task_id: str,
        label: str,
        png: bytes,
        attempt: int,
        cancelled: Callable[[], bool],
        timeout_s: int,
        kind: str = "tnreginet",
    ) -> CaptchaAnswer:
        with session_scope() as db:
            row = CaptchaRequest(
                analysis_id=analysis_id, task_id=task_id, kind=kind, label=label,
                image_b64=base64.b64encode(png).decode(), attempt=attempt,
            )
            db.add(row)
            db.flush()
            cid = row.id
        slot = _Slot()
        with self._lock:
            self._slots[cid] = slot
        emit(analysis_id, "ec_fetch", f"CAPTCHA waiting: {label}", level="warn", captcha_id=cid, kind="captcha")
        deadline = time.time() + timeout_s
        try:
            while True:
                if slot.event.wait(1.0):
                    break
                if cancelled():
                    self._finish(cid, "expired")
                    return CaptchaAnswer("cancel")
                if time.time() > deadline:
                    self._finish(cid, "expired")
                    emit(analysis_id, "ec_fetch", f"CAPTCHA timed out: {label}", level="error")
                    return CaptchaAnswer("skip")
            self._finish(cid, {"answer": "solved", "refresh": "refresh", "skip": "skipped"}.get(slot.action, "expired"), slot.text)
            return CaptchaAnswer(slot.action, slot.text)
        finally:
            with self._lock:
                self._slots.pop(cid, None)

    # ---- api side
    def resolve(self, captcha_id: str, action: str, text: str = "") -> bool:
        with self._lock:
            slot = self._slots.get(captcha_id)
            if slot is None or slot.event.is_set():  # unknown, or already answered (e.g. a double click)
                return False
            slot.action, slot.text = action, text
            slot.event.set()
        return True

    def pending_ids(self) -> set[str]:
        with self._lock:
            return set(self._slots)

    def cancel_analysis(self, analysis_id: str) -> None:
        with session_scope() as db:
            ids = [r.id for r in db.query(CaptchaRequest).filter_by(analysis_id=analysis_id, status="pending").all()]
        for cid in ids:
            self.resolve(cid, "cancel")

    # ---- housekeeping
    def expire_stale(self) -> None:
        """On startup no worker is waiting any more: close every pending request."""
        with session_scope() as db:
            for r in db.query(CaptchaRequest).filter_by(status="pending").all():
                r.status, r.resolved_at = "expired", now()

    @staticmethod
    def _finish(cid: str, status: str, answer: str = "") -> None:
        with session_scope() as db:
            r = db.get(CaptchaRequest, cid)
            if r:
                r.status, r.answer, r.resolved_at = status, answer if status == "solved" else "", now()


broker = CaptchaBroker()
