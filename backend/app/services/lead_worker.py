"""Background loop: reads new WhatsApp messages into leads, saves media, retries map links and moves each lead's EC analysis along.

One daemon thread, one pass every INTERVAL seconds. Every step is wrapped so a failure is written to the Activity log and the loop
carries on. Switched off with LEAD_WORKER=0 (the tests do this). Nothing here sends a WhatsApp message.
"""
from __future__ import annotations

import logging
import threading

from ..config import env
from ..db import session_scope
from ..models import now
from ..settings_schema import effective
from . import jina_keys, lead_ec, lead_extract, lead_log, pipeline, wa_media

log = logging.getLogger("plotwise.leads")
INTERVAL = 30.0
QUIET_S = 20.0  # a sender who is still sending is read on the next pass
STATE: dict = {"started_at": None, "last_pass_at": None, "passes": 0, "last_error": ""}
_stop = threading.Event()
_thread: threading.Thread | None = None


def alive() -> bool:
    return bool(_thread and _thread.is_alive())


def _step(name: str, fn) -> None:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        msg = lead_log.safe(e)
        STATE["last_error"] = f"{name}: {msg}"
        log.warning("%s failed", name, exc_info=True)
        lead_log.log("system", f"{name} failed: {msg}", "error")


def once() -> None:
    """One pass. Exposed so it can be run (and tested) without the thread."""
    def read() -> None:
        with session_scope() as db:
            auto = bool(effective(db)["leads.auto_extract"])
        if auto and env().has_gemini:
            lead_extract.run(quiet_s=QUIET_S)

    _step("Checking the Jina keys", jina_keys.check_if_due)
    _step("Reading new messages", read)
    _step("Saving media", wa_media.download_pending)  # a received media id only lives for 7 days
    _step("Retrying map links", lead_ec.resolve_pins)
    _step("Moving EC analyses along", lead_ec.tick)
    _step("Reading new TNRERA registrations", pipeline.keep_rera_current)
    _step("Reading CMDA's approved layouts", pipeline.keep_cmda_current)
    STATE.update(last_pass_at=now().isoformat(), passes=STATE["passes"] + 1)


def _loop() -> None:
    _stop.wait(10.0)  # let the app finish starting
    lead_log.log("system", f"Background reader started: it checks for new messages, media and EC progress every {int(INTERVAL)} seconds")
    while not _stop.is_set():
        once()
        _stop.wait(INTERVAL)


def start() -> None:
    global _thread
    if not env().lead_worker or alive():
        return
    _stop.clear()
    STATE["started_at"] = now().isoformat()
    _thread = threading.Thread(target=_loop, name="lead-worker", daemon=True)
    _thread.start()


def stop() -> None:
    _stop.set()
