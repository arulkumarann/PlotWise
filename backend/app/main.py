from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import ROOT, env
from .db import init_db
from .routers import analyses, captchas, meta
from .services import pipeline


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    pipeline.recover_after_restart()
    yield


app = FastAPI(title="PlotWise API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=env().cors_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(meta.router)
app.include_router(analyses.router)
app.include_router(captchas.router)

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
