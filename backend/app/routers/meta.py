from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import env
from ..db import get_db
from ..models import GeoVillage, ReraProject
from ..progress import stage_catalog
from ..services import gemini, jina_keys, lead_class, lead_log, own_search, pipeline, plain, tngis, tnrera, websearch
from ..settings_schema import SCHEMA, class_numbers, effective, reset_values, save_values

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/meta")
def meta(db: Session = Depends(get_db)):
    e, s = env(), effective(db)
    return {
        "stages": stage_catalog(),
        "env": {"gemini": e.has_gemini, "tngis_credentials": e.has_tngis, "tngis_calibrated": tngis.status()["calibrated"],
                "web_providers": websearch.configured_providers(), "web_active": websearch.chain(s),
                "gemini_grounding": gemini.grounding_status()},
        "counts": pipeline.data_counts(),
        "sync": pipeline.SYNC,
    }


# ------------------------------------------------------------------ search keys
@router.get("/jina-keys")
def search_keys():
    """Which Jina key is in use and how many tokens each has left. Names only, never a key."""
    return jina_keys.status()


@router.post("/jina-keys/check")
def check_search_keys():
    jina_keys.check()
    return jina_keys.status()


@router.get("/own-search")
def own_search_status():
    """Our own web search (SearXNG + Crawl4AI): is it on this server, and is it running now?"""
    return own_search.status()


@router.post("/own-search/check")
def check_own_search():
    """One small search with it, which also starts it when it is asleep."""
    t0 = time.time()
    try:
        n, error = len(websearch.search_own("plots for sale in Chennai", [], 5)), ""
    except websearch.SearchError as e:
        n, error = 0, plain.web(e)
    return {"results": n, "seconds": round(time.time() - t0, 1), "error": error, "status": own_search.status()}


# ------------------------------------------------------------------ settings
@router.get("/settings")
def get_settings(db: Session = Depends(get_db)):
    return {"schema": SCHEMA, "values": effective(db)}


def _recheck(db: Session, before: dict[str, Any], after: dict[str, Any]) -> int:
    """A changed number in the class rules counts at once for every lead that is already analysed."""
    if before == class_numbers(after):
        return 0
    n = lead_class.recheck(db)
    if n:
        lead_log.log("system", f"Settings changed: the class of {n} analysed lead(s) was worked out again")
    return n


@router.put("/settings")
def put_settings(values: dict[str, Any], db: Session = Depends(get_db)):
    before = class_numbers(effective(db))
    saved = save_values(db, values)
    return {"schema": SCHEMA, "values": saved, "rechecked": _recheck(db, before, saved)}


@router.post("/settings/reset")
def reset_settings(db: Session = Depends(get_db)):
    before = class_numbers(effective(db))
    reset_values(db)
    saved = effective(db)
    return {"schema": SCHEMA, "values": saved, "rechecked": _recheck(db, before, saved)}


# ------------------------------------------------------------------ data sources
@router.get("/data/status")
def data_status():
    return {"counts": pipeline.data_counts(), "sync": pipeline.SYNC}


@router.post("/data/{kind}/sync")
def start_sync(kind: str):
    fn = {"rera": lambda _ev: pipeline.sync_rera(), "geo": lambda _ev: pipeline.sync_geo(), "cmda": pipeline.sync_cmda}.get(kind)
    if fn is None:
        raise HTTPException(404, "Unknown data source")

    def job(ev):
        try:
            fn(ev)
        except Exception:  # noqa: BLE001  (state is kept in SYNC)
            pass

    if not pipeline.jobs.start(f"sync:{kind}", job):
        raise HTTPException(409, "Already syncing")
    return {"ok": True}


@router.get("/geo/zones")
def zones(db: Session = Depends(get_db)):
    q = db.query(GeoVillage.zone_id, GeoVillage.zone).distinct().order_by(GeoVillage.zone)
    return [{"id": a, "name": b} for a, b in q.all()]


@router.get("/geo/districts")
def districts(zone: str, db: Session = Depends(get_db)):
    q = db.query(GeoVillage.district_id, GeoVillage.district).filter(GeoVillage.zone == zone).distinct().order_by(GeoVillage.district)
    return [{"id": a, "name": b} for a, b in q.all()]


@router.get("/geo/sros")
def sros(zone: str, district: str, db: Session = Depends(get_db)):
    q = (db.query(GeoVillage.sro_id, GeoVillage.sro).filter(GeoVillage.zone == zone, GeoVillage.district == district)
         .distinct().order_by(GeoVillage.sro))
    return [{"id": a, "name": b} for a, b in q.all()]


@router.get("/geo/villages")
def villages(zone: str, district: str, sro: str, db: Session = Depends(get_db)):
    q = (db.query(GeoVillage.village_id, GeoVillage.village)
         .filter(GeoVillage.zone == zone, GeoVillage.district == district, GeoVillage.sro == sro).order_by(GeoVillage.village))
    return [{"id": a, "name": b} for a, b in q.all()]


# ------------------------------------------------------------------ layout discovery
def _rera_item(p: ReraProject, dist: float | None = None, score: float | None = None) -> dict[str, Any]:
    return {
        "reg_no": p.reg_no, "project_name": tnrera.display_name(p), "registered_as": p.project_name, "developer": tnrera.developer(p.promoter),
        "village": p.village, "taluk": p.taluk, "district": p.district, "plots": p.plots, "lat": p.lat, "lon": p.lon,
        "reg_date": p.reg_date.isoformat() if p.reg_date else None, "survey_numbers": p.survey_numbers or [],
        "distance_km": dist, "score": score,
    }


@router.get("/rera/search")
def rera_search(q: str = Query(min_length=2), db: Session = Depends(get_db)):
    return [_rera_item(p, score=s) for s, p in tnrera.find_by_name(db, q, limit=10, min_score=0.45)]


@router.get("/rera/nearby")
def rera_nearby(lat: float, lon: float, radius: float = 10, db: Session = Depends(get_db)):
    """Registered layouts within `radius` km, nearest first. `suggested` marks the ones the Settings rules pick."""
    rows, picks = tnrera.pick(db, lat, lon, radius, effective(db))
    return [{**_rera_item(p, dist=d), "suggested": p.reg_no in picks} for d, p in rows]


class GeminiSuggest(BaseModel):
    area: str = ""
    lat: float | None = None
    lon: float | None = None
    radius_km: float = 10


@router.post("/suggest/gemini")
def suggest_gemini(body: GeminiSuggest, db: Session = Depends(get_db)):
    if not env().has_gemini:
        raise HTTPException(400, "GEMINI_API_KEY is not set")
    model = effective(db)["gemini.model"]
    try:
        return gemini.suggest_layouts(body.area, body.lat, body.lon, body.radius_km, model)
    except gemini.GeminiError as e:
        raise HTTPException(502, str(e)) from None
