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

# ---- auto-solver (Gemini Helium OCR, separate key from the main Gemini) ----
_AUTO_PROMPT = "Extract all text exactly as written dont make any mistakes."


def _auto_enabled() -> bool:
    """Read the toggle. False on any error so a bad setting never blocks searches."""
    try:
        from ..settings_schema import effective
        with session_scope() as db:
            return bool(effective(db).get("ec.captcha_auto_solve", False))
    except Exception:
        return False


def _auto_solve(png: bytes) -> str:
    """OCR the CAPTCHA with Gemini Helium. Returns '' on any failure."""
    try:
        from ..config import env
        e = env()
        api_key = e.captcha_gemini_api_key
        if not api_key:
            return ""
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=e.captcha_gemini_model or "gemini-helium",
            contents=[
                types.Part.from_bytes(data=png, mime_type="image/png"),
                _AUTO_PROMPT,
            ],
        )
        text = (response.text or "").strip()
        text = "".join(text.split())
        return text[:12]
    except Exception:
        return ""


@dataclass
class _Slot:
    event: threading.Event = field(default_factory=threading.Event)
    action: str = ""
    text: str = ""
    seen: float = 0.0  # when its picture was last opened on the website


SEEN_GRACE_S = 60  # someone who just opened the picture gets this long to type it before it is replaced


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
        timeout_s: float,
        kind: str = "tnreginet",
        renew_s: float = 0,
    ) -> CaptchaAnswer:
        """Put a CAPTCHA in the queue and wait for its answer, for at most timeout_s. With renew_s, the answer is "renew" once the picture
        is that old: the portal's page behind it goes stale, so the caller opens a new one and asks again with `ask_again`."""
        cid = self._queue(analysis_id, task_id, label, png, attempt, kind)

        # ---- auto-solver first (if enabled)
        if _auto_enabled() and not cancelled():
            auto_text = _auto_solve(png)
            if auto_text:
                self._finish(cid, "solved", auto_text)
                emit(analysis_id, "ec_fetch", f"CAPTCHA auto-solved: {label}", captcha_id=cid, kind="captcha")
                return CaptchaAnswer("answer", auto_text)
            emit(analysis_id, "ec_fetch", f"CAPTCHA auto-solve failed, waiting for you: {label}",
                 level="warn", captcha_id=cid, kind="captcha")

        return self._wait_for_person(cid, analysis_id, label, cancelled, timeout_s, renew_s)

    def ask_again(self, analysis_id: str, task_id: str, label: str, png: bytes, attempt: int, cancelled: Callable[[], bool], timeout_s: float,
                  kind: str = "tnreginet", renew_s: float = 0) -> CaptchaAnswer:
        """The new picture of a CAPTCHA that is already waiting for a person."""
        cid = self._queue(analysis_id, task_id, label, png, attempt, kind)
        return self._wait_for_person(cid, analysis_id, label, cancelled, timeout_s, renew_s, again=True)

    @staticmethod
    def _queue(analysis_id: str, task_id: str, label: str, png: bytes, attempt: int, kind: str) -> str:
        with session_scope() as db:
            row = CaptchaRequest(
                analysis_id=analysis_id, task_id=task_id, kind=kind, label=label,
                image_b64=base64.b64encode(png).decode(), attempt=attempt,
            )
            db.add(row)
            db.flush()
            return row.id

    def _wait_for_person(self, cid: str, analysis_id: str, label: str, cancelled: Callable[[], bool], timeout_s: float, renew_s: float,
                         again: bool = False) -> CaptchaAnswer:
        slot = _Slot()
        with self._lock:
            self._slots[cid] = slot
        emit(analysis_id, "ec_fetch", f"{'New CAPTCHA' if again else 'CAPTCHA'} waiting: {label}", level="warn", captcha_id=cid, kind="captcha")
        asked = time.time()
        deadline = asked + timeout_s
        try:
            while True:
                if slot.event.wait(1.0):
                    break
                if cancelled():
                    self._finish(cid, "expired")
                    return CaptchaAnswer("cancel")
                t = time.time()
                if t > deadline:
                    self._finish(cid, "expired")
                    emit(analysis_id, "ec_fetch", f"CAPTCHA timed out: {label}", level="error")
                    return CaptchaAnswer("late")
                if renew_s and t > max(asked + renew_s, slot.seen + SEEN_GRACE_S):
                    self._finish(cid, "renewed")
                    return CaptchaAnswer("renew")
            self._finish(cid, {"answer": "solved", "refresh": "refresh", "skip": "skipped"}.get(slot.action, "expired"), slot.text)
            return CaptchaAnswer(slot.action, slot.text)
        finally:
            with self._lock:
                self._slots.pop(cid, None)

    # ---- api side
    def resolve(self, captcha_id: str, action: str, text: str = "") -> bool:
        with self._lock:
            slot = self._slots.get(captcha_id)
            if slot is None or slot.event.is_set():
                return False
            slot.action, slot.text = action, text
            slot.event.set()
        return True

    def opened(self, captcha_id: str) -> None:
        """Its picture was opened on the website."""
        with self._lock:
            slot = self._slots.get(captcha_id)
            if slot is not None:
                slot.seen = time.time()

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
