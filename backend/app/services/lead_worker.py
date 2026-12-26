"""Background loop: reads new WhatsApp messages into leads and moves each lead's EC analysis along.

One daemon thread, one pass every INTERVAL seconds. Every step is wrapped so a failure is logged and the loop carries on.
Switched off with LEAD_WORKER=0 (the tests do this). Nothing here sends a WhatsApp message.
"""
from __future__ import annotations

import logging
import threading

from ..config import env
from ..db import session_scope
from ..settings_schema import effective
from . import lead_ec, lead_extract, wa_media

log = logging.getLogger("plotwise.leads")
INTERVAL = 30.0
_stop = threading.Event()
_thread: threading.Thread | None = None


def once() -> None:
    """One pass. Exposed so it can be run (and tested) without the thread."""
    try:
        with session_scope() as db:
            auto = bool(effective(db)["leads.auto_extract"])
        if auto and env().has_gemini:
            lead_extract.run()
    except Exception:  # noqa: BLE001
        log.warning("reading new messages failed", exc_info=True)
    try:
        wa_media.download_pending()  # first: a received media id only lives for 7 days
    except Exception:  # noqa: BLE001
        log.warning("downloading media failed", exc_info=True)
    try:
        lead_ec.resolve_pins()
    except Exception:  # noqa: BLE001
        log.warning("resolving pin links failed", exc_info=True)
    try:
        lead_ec.tick()
    except Exception:  # noqa: BLE001
        log.warning("moving lead analyses along failed", exc_info=True)


def _loop() -> None:
    _stop.wait(10.0)  # let the app finish starting
    while not _stop.is_set():
        once()
        _stop.wait(INTERVAL)


def start() -> None:
    global _thread
    if not env().lead_worker or (_thread and _thread.is_alive()):
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="lead-worker", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
