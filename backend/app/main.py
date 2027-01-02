from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import auth
from .config import ROOT, env
from .db import init_db, session_scope
from .routers import analyses, captchas, leads, meta, share, whatsapp
from .services import lead_class, lead_ec, lead_log, lead_worker, own_search, pipeline, tnrera


def _recheck_old_classes() -> None:
    """After an update that changed the class rule: leads classed under the old rule follow the new one straight away."""
    try:
        counted = pipeline.recount_old()
        if counted:
            lead_log.log("system", f"Plots sold were counted again for {counted} nearby layouts (only sales of that layout, after its registration)", "ok")
        with session_scope() as db:
            n = lead_class.recheck(db, outdated_only=True)
        if n:
            lead_log.log("system", f"New class rule: {n} analysed lead(s) were classed again with it", "ok")
    except Exception:  # noqa: BLE001 - never keep the server from starting
        logging.getLogger("plotwise.leads").warning("Re-checking lead classes failed", exc_info=True)


def _city_registrations() -> None:
    try:
        with session_scope() as db:
            n = tnrera.refresh_town_rows(db)
        if n:
            lead_log.log("system", f"{n} city registrations were read again: they are now searched by their town survey number (T.S. No.)", "ok")
    except Exception:  # noqa: BLE001 - never keep the server from starting
        logging.getLogger("plotwise.leads").warning("Reading the city registrations again failed", exc_info=True)


def _names() -> None:
    try:
        lead_ec.name_by_land()
    except Exception:  # noqa: BLE001 - only names: never keep the server from starting
        logging.getLogger("plotwise.leads").warning("Renaming the analyses failed", exc_info=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    auth.check_startup()
    init_db()
    interrupted = pipeline.recover_after_restart()
    _city_registrations()
    _names()
    _recheck_old_classes()
    pipeline.resume(interrupted)
    lead_worker.start()
    yield
    lead_worker.stop()
    pipeline.jobs.stop_all()
    own_search.stop()


_open = not auth.enabled()  # the API docs list every route, so they are only served when sign-in is off
app = FastAPI(title="PlotWise API", version="1.0.0", lifespan=lifespan,
              docs_url="/docs" if _open else None, redoc_url=None, openapi_url="/openapi.json" if _open else None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=env().cors_list,
    allow_origin_regex=env().cors_origin_regex or None,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["meta"])
def health():
    return {"ok": True}


_guard = [Depends(auth.require_auth)]
app.include_router(auth.router)
# The provider/Meta webhook cannot sign in: it is public by design, protected by its secret URL segment + verify token.
app.include_router(whatsapp.public)
app.include_router(whatsapp.private, dependencies=_guard)
# The two Excels by link: public by design, each behind a long random address that can be renewed or turned off.
app.include_router(share.public)
app.include_router(share.private, dependencies=_guard)
app.include_router(meta.router, dependencies=_guard)
app.include_router(leads.router, dependencies=_guard)
app.include_router(analyses.router, dependencies=_guard)
app.include_router(captchas.router, dependencies=_guard)

# Optional: serve the built frontend from the same process (handy locally; deploy it separately in production)
_dist = Path(ROOT / "frontend" / "dist")
if _dist.exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        f = _dist / full_path
        if full_path and f.is_file() and ".." not in full_path:
            return FileResponse(f)
        return FileResponse(_dist / "index.html")
