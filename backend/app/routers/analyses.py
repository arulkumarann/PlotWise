from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import env
from ..db import SessionLocal, get_db
from ..models import Analysis, CaptchaRequest, ECEntry, ECTask, Event, Layout
from ..progress import emit, stage_catalog
from ..serialize import row, rows
from ..services import ec_dates, ec_gaps, leads_excel, pipeline, plan_check, websearch
from ..services.analytics import fill_prices
from ..services.captcha import broker
from ..services.ec_parser import parse_ec_pdf
from ..settings_schema import effective

router = APIRouter(prefix="/api", tags=["analyses"])

LAYOUT_EDITABLE = {
    "developer", "project_name", "phase", "city", "region", "micro_market", "project_type", "current_status",
    "launched_sqft", "launched_units", "unsold_units", "unit_size_range", "launch_bsp", "current_bsp", "absorbed_pct",
    "launch_date", "completion_date", "lat", "lon", "village", "taluk", "district", "rera_no", "survey_numbers",
    "notes", "enabled", "role", "sort",
}


# ------------------------------------------------------------------ schemas
class LayoutIn(BaseModel):
    project_name: str = Field(min_length=1, max_length=200)
    role: str = "peer"
    source: str = "manual"
    developer: str = ""
    village: str = ""
    taluk: str = ""
    district: str = ""
    rera_no: str = ""
    lat: float | None = None
    lon: float | None = None
    survey_numbers: list[str] = []


class AnalysisIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    subject_name: str = ""
    subject_lat: float | None = None
    subject_lon: float | None = None
    radius_km: float = 10.0
    layouts: list[LayoutIn] = []
    overrides: dict[str, Any] = {}


class AnalysisPatch(BaseModel):
    name: str | None = None
    subject_name: str | None = None
    subject_lat: float | None = None
    subject_lon: float | None = None
    radius_km: float | None = None
    overrides: dict[str, Any] | None = None


class LayoutPatch(BaseModel):
    model_config = {"extra": "ignore"}
    developer: str | None = None
    project_name: str | None = None
    phase: str | None = None
    city: str | None = None
    region: str | None = None
    micro_market: str | None = None
    project_type: str | None = None
    current_status: str | None = None
    launched_sqft: float | None = None
    launched_units: int | None = None
    unsold_units: int | None = None
    unit_size_range: str | None = None
    launch_bsp: float | None = None
    current_bsp: str | None = None
    absorbed_pct: float | None = None
    launch_date: date | None = None
    completion_date: date | None = None
    lat: float | None = None
    lon: float | None = None
    village: str | None = None
    taluk: str | None = None
    district: str | None = None
    rera_no: str | None = None
    survey_numbers: list[str] | None = None
    notes: str | None = None
    enabled: bool | None = None
    role: str | None = None
    sort: int | None = None


class EntryPatch(BaseModel):
    is_first_sale: bool | None = None
    consideration: float | None = None
    market_value: float | None = None
    area_sqft: float | None = None
    property_type: str | None = None
    nature: str | None = None
    plot_nos: list[str] | None = None
    executants_en: list[str] | None = None
    claimants_en: list[str] | None = None


# ------------------------------------------------------------------ helpers
def _get(db: Session, aid: str) -> Analysis:
    a = db.get(Analysis, aid)
    if not a:
        raise HTTPException(404, "Analysis not found")
    return a


def _new_layout(aid: str, data: LayoutIn, sort: int) -> Layout:
    lay = Layout(analysis_id=aid, sort=sort, **{k: v for k, v in data.model_dump().items()})
    prov = {k: {"source": "user"} for k in ("project_name", "village", "taluk", "district", "developer", "rera_no", "survey_numbers", "lat", "lon") if getattr(lay, k)}
    lay.provenance = prov
    return lay


def _ec_file(t: ECTask) -> Path | None:
    """The EC PDF saved for a search, if it is still on disk (and inside the app's own ec folder)."""
    if not t.pdf_path:
        return None
    p = Path(t.pdf_path).resolve()
    root = (env().data_dir / "ec").resolve()
    return p if p.is_file() and root in p.parents else None


def _detail(db: Session, a: Analysis) -> dict[str, Any]:
    running = pipeline.jobs.running(a.id)  # first: a job that ends while this is put together is then asked for once more
    layouts = db.query(Layout).filter_by(analysis_id=a.id).order_by(Layout.sort, Layout.project_name).all()
    tasks = db.query(ECTask).filter_by(analysis_id=a.id).all()
    n_entries = db.query(ECEntry).filter_by(analysis_id=a.id).count()
    pend = db.query(CaptchaRequest).filter_by(analysis_id=a.id, status="pending").count()
    st = effective(db, a.overrides)
    lay_rows = rows(layouts)
    for lr, lay in zip(lay_rows, layouts):  # the EC period this layout will be searched for (portal data limits are applied at run time)
        ws, we, why = ec_dates.desired_window(lay.launch_date, int(st["ec.years_before_launch"]), str(st["ec.start_date"]), str(st["ec.end_date"]))
        lr["ec_window"] = {"start": ec_dates.fmt(ws), "end": ec_dates.fmt(we), "why": why}
        lr["problems"] = plan_check.problems(db, lay)  # what to put right before anyone types a CAPTCHA
        lr["gaps"] = [] if running else ec_gaps.of_layout(lay, tasks)
    return {
        "analysis": row(a),
        "layouts": lay_rows,
        "tasks": [{**r, "has_pdf": _ec_file(t) is not None} for r, t in zip(rows(tasks, exclude=("pdf_path", "html_path")), tasks)],
        "stages": stage_catalog(),
        "entries_count": n_entries,
        "pending_captchas": pend,
        "running": running,
    }


# ------------------------------------------------------------------ crud
@router.post("/analyses")
def create_analysis(body: AnalysisIn, db: Session = Depends(get_db)):
    a = Analysis(name=body.name, subject_name=body.subject_name, subject_lat=body.subject_lat,
                 subject_lon=body.subject_lon, radius_km=body.radius_km, overrides=body.overrides)
    db.add(a)
    db.flush()
    for i, l in enumerate(body.layouts):
        db.add(_new_layout(a.id, l, i))
    db.commit()
    emit(a.id, "", f"Analysis created with {len(body.layouts)} layouts")
    return _detail(db, a)


@router.get("/analyses")
def list_analyses(db: Session = Depends(get_db)):
    out = []
    for a in db.query(Analysis).order_by(Analysis.created_at.desc()).all():
        d = row(a)
        d["layout_count"] = db.query(Layout).filter_by(analysis_id=a.id, enabled=True).count()
        d["entries_count"] = db.query(ECEntry).filter_by(analysis_id=a.id).count()
        d["pending_captchas"] = db.query(CaptchaRequest).filter_by(analysis_id=a.id, status="pending").count()
        out.append(d)
    return out


@router.get("/analyses/{aid}")
def get_analysis(aid: str, db: Session = Depends(get_db)):
    return _detail(db, _get(db, aid))


@router.patch("/analyses/{aid}")
def patch_analysis(aid: str, body: AnalysisPatch, db: Session = Depends(get_db)):
    a = _get(db, aid)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(a, k, v)
    db.commit()
    return _detail(db, a)


@router.delete("/analyses/{aid}")
def delete_analysis(aid: str, db: Session = Depends(get_db)):
    pipeline.delete_analysis(db, _get(db, aid))
    return {"ok": True}


# ------------------------------------------------------------------ layouts
@router.post("/analyses/{aid}/layouts")
def add_layout(aid: str, body: LayoutIn, db: Session = Depends(get_db)):
    a = _get(db, aid)
    n = db.query(Layout).filter_by(analysis_id=aid).count()
    db.add(_new_layout(aid, body, n))
    db.commit()
    return _detail(db, a)


@router.patch("/layouts/{lid}")
def patch_layout(lid: str, body: LayoutPatch, db: Session = Depends(get_db)):
    lay = db.get(Layout, lid)
    if not lay:
        raise HTTPException(404, "Layout not found")
    prov = dict(lay.provenance or {})
    for k, v in body.model_dump(exclude_unset=True).items():
        if k not in LAYOUT_EDITABLE:
            continue
        setattr(lay, k, v)
        if k not in ("enabled", "role", "sort", "notes"):
            prov[k] = {"source": "user"}
    lay.provenance = prov
    a = db.get(Analysis, lay.analysis_id)
    pipeline.recompute_layout(db, lay, effective(db, a.overrides))
    db.commit()
    return row(lay)


@router.delete("/layouts/{lid}")
def delete_layout(lid: str, db: Session = Depends(get_db)):
    lay = db.get(Layout, lid)
    if not lay:
        raise HTTPException(404, "Layout not found")
    for model in (ECEntry, ECTask):
        db.query(model).filter_by(layout_id=lid).delete()
    db.delete(lay)
    db.commit()
    return {"ok": True}


class PlanEntry(BaseModel):
    zone: str = ""
    district: str = ""
    sro: str = ""
    villages: list[dict[str, Any]] = []
    confidence: float = 0.0
    note: str = ""
    alternatives: list[dict[str, Any]] = []


@router.put("/layouts/{lid}/plan")
def put_plan(lid: str, body: list[PlanEntry], db: Session = Depends(get_db)):
    lay = db.get(Layout, lid)
    if not lay:
        raise HTTPException(404, "Layout not found")
    lay.plan = [p.model_dump() for p in body]
    prov = dict(lay.provenance or {})
    prov["plan"] = {"source": "user"}
    lay.provenance = prov
    db.commit()
    return row(lay)


# ------------------------------------------------------------------ phases
def _start(db: Session, a: Analysis, status: str, job) -> None:
    """Start its job. The status is saved first: a job that ends at once must not be shown as running afterwards."""
    if pipeline.jobs.running(a.id):
        raise HTTPException(409, "This analysis is already running")
    before = (a.status, a.error)
    a.status, a.error, a.restarts, a.then_run = status, "", 0, False
    db.commit()
    if not pipeline.jobs.start(a.id, job):
        a.status, a.error = before
        db.commit()
        raise HTTPException(409, "This analysis is already running")


@router.post("/analyses/{aid}/prepare")
def prepare(aid: str, db: Session = Depends(get_db)):
    a = _get(db, aid)
    if not db.query(Layout).filter_by(analysis_id=aid, enabled=True).count():
        raise HTTPException(400, "Add at least one layout first")
    _start(db, a, "preparing", lambda ev: pipeline.prepare(aid, ev))
    return {"ok": True}


@router.post("/analyses/{aid}/run")
def run(aid: str, fresh: bool = False, db: Session = Depends(get_db)):
    """Run the searches. Finished ones are kept and only failed ones repeat; fresh=true asks the portal for everything again."""
    a = _get(db, aid)
    if fresh:
        if pipeline.jobs.running(aid):
            raise HTTPException(409, "This analysis is already running")
        pipeline.forget_searches(aid)
    _start(db, a, "running", lambda ev: pipeline.run_analysis(aid, ev))
    return {"ok": True}


@router.post("/analyses/{aid}/websites")
def refresh_websites(aid: str, db: Session = Depends(get_db)):
    """Read website prices and details again (no CAPTCHA; the ECs stay as they are)."""
    _get(db, aid)
    if not websearch.pick_provider("auto"):
        raise HTTPException(400, "Web search is off: add JINA_API_KEY to the server's .env, or install our own search there")
    if not pipeline.jobs.start(aid, lambda ev: pipeline.refresh_websites(aid, ev)):
        raise HTTPException(409, "This analysis is already running")
    return {"ok": True}


@router.post("/analyses/{aid}/cancel")
def cancel(aid: str, db: Session = Depends(get_db)):
    _get(db, aid)
    pipeline.jobs.cancel(aid)
    broker.cancel_analysis(aid)
    return {"ok": True}


@router.post("/analyses/{aid}/recompute")
def recompute(aid: str, db: Session = Depends(get_db)):
    a = _get(db, aid)
    s = effective(db, a.overrides)
    for lay in db.query(Layout).filter_by(analysis_id=aid).all():
        pipeline.recompute_layout(db, lay, s)
    db.commit()
    return _detail(db, a)


# ------------------------------------------------------------------ entries
@router.get("/analyses/{aid}/entries")
def entries(aid: str, layout_id: str | None = None, db: Session = Depends(get_db)):
    """Every EC entry. `own` says why it belongs to the layout itself; empty = something else on the same survey number."""
    a = _get(db, aid)
    q = db.query(ECEntry).filter_by(analysis_id=aid)
    if layout_id:
        q = q.filter_by(layout_id=layout_id)
    items = q.order_by(ECEntry.reg_date, ECEntry.serial).all()
    s, own = effective(db, a.overrides), {}
    for lay in db.query(Layout).filter_by(analysis_id=aid).all():
        own.update(pipeline.own_entries(db, lay, [e for e in items if e.layout_id == lay.id], s))
    return [{**r, "own": own.get(r["id"], "")} for r in rows(items)]


@router.patch("/entries/{eid}")
def patch_entry(eid: str, body: EntryPatch, db: Session = Depends(get_db)):
    e = db.get(ECEntry, eid)
    if not e:
        raise HTTPException(404, "Entry not found")
    data = body.model_dump(exclude_unset=True)
    if "is_first_sale" in data:
        e.overridden = True
    for k, v in data.items():
        setattr(e, k, v)
    a = db.get(Analysis, e.analysis_id)
    s = effective(db, a.overrides)
    lay = db.get(Layout, e.layout_id)
    fill_prices([e], s)
    m = pipeline.recompute_layout(db, lay, s)
    db.commit()
    return {"entry": row(e), "layout": row(lay), "metrics": m}


@router.post("/layouts/{lid}/ec-upload")
async def upload_ec(lid: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Use an EC PDF you already downloaded instead of (or in addition to) a live search."""
    lay = db.get(Layout, lid)
    if not lay:
        raise HTTPException(404, "Layout not found")
    data = await file.read()
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "That file is not a PDF")
    try:
        parsed = await asyncio.to_thread(parse_ec_pdf, data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(422, f"Could not read this EC: {str(e)[:160]}") from None
    task = ECTask(analysis_id=lay.analysis_id, layout_id=lid, zone="", district="", sro=parsed.sro, status="done",
                  message=f"Uploaded EC ({(file.filename or 'file.pdf')[:80]})", items=[{"village": parsed.village, "survey": parsed.survey_details, "sub": ""}],
                  signature=f"upload-{len(data)}-{file.filename}"[:40])
    db.add(task)
    db.flush()
    saved = env().data_dir / "ec" / lay.analysis_id / f"{task.id}.pdf"  # kept so "View EC" can open it; removed with the analysis
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(data)
    task.pdf_path = str(saved)
    n = pipeline.store_parsed(db, lay.analysis_id, lid, task.id, parsed)
    task.entry_count = n
    a = db.get(Analysis, lay.analysis_id)
    pipeline.recompute_layout(db, lay, effective(db, a.overrides))
    if a.status in ("draft", "plan_ready"):
        a.status, a.stage, a.stage_progress, a.progress = "review", "export", 1.0, 1.0
    db.commit()
    emit(lay.analysis_id, "parse", f"{lay.project_name}: uploaded EC with {n} entries", level="ok")
    return {"entries": n, "village": parsed.village, "sro": parsed.sro}


@router.get("/ec-files/{task_id}")
def view_ec(task_id: str, db: Session = Depends(get_db)):
    """The EC certificate itself, shown in the browser's PDF viewer."""
    t = db.get(ECTask, task_id)
    f = _ec_file(t) if t else None
    if f is None:
        raise HTTPException(404, "No EC file is stored for this search")
    return FileResponse(f, media_type="application/pdf", content_disposition_type="inline", filename=f"EC-{task_id}.pdf")


# ------------------------------------------------------------------ export
@router.get("/analyses/{aid}/export.xlsx")
def export_xlsx(aid: str, db: Session = Depends(get_db)):
    a = _get(db, aid)
    data = pipeline.make_workbook(aid)
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in a.name).strip() or "plotwise"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'},
    )


@router.get("/analyses/{aid}/preview")
def preview_xlsx(aid: str, db: Session = Depends(get_db)):
    """The same workbook as the download, as rows for the website (so Excel 2 can be read in the browser)."""
    _get(db, aid)
    return leads_excel.preview_workbook(pipeline.make_workbook(aid), max_rows=400, max_cols=120)


# ------------------------------------------------------------------ live events
def _event_row(r: Event) -> dict[str, Any]:
    return {"id": r.id, "ts": r.ts.isoformat(), "stage": r.stage, "level": r.level, "message": r.message, "data": r.data}


@router.get("/analyses/{aid}/log")
def log(aid: str, since: int = 0, limit: int = 500, db: Session = Depends(get_db)):
    q = db.query(Event).filter(Event.analysis_id == aid, Event.id > since).order_by(Event.id).limit(limit)
    return [_event_row(r) for r in q.all()]


def _poll(aid: str, last: int) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    with SessionLocal() as db:
        evs = db.query(Event).filter(Event.analysis_id == aid, Event.id > last).order_by(Event.id).limit(200).all()
        a = db.get(Analysis, aid)
        state = None
        if a:
            pend = db.query(CaptchaRequest).filter_by(analysis_id=aid, status="pending").count()
            state = {"status": a.status, "stage": a.stage, "stage_progress": a.stage_progress, "progress": a.progress,
                     "error": a.error, "pending_captchas": pend}
        return [_event_row(r) for r in evs], state


@router.get("/analyses/{aid}/events")
async def events(aid: str, request: Request, since: int = Query(0)):
    async def gen():
        last = since
        prev_state = None
        beat = 0
        yield "retry: 2000\n\n"
        while True:
            if await request.is_disconnected():
                break
            evs, state = await asyncio.to_thread(_poll, aid, last)
            for e in evs:
                last = e["id"]
                yield f"id: {last}\nevent: log\ndata: {json.dumps(e)}\n\n"
            if state is not None and state != prev_state:
                prev_state = state
                yield f"event: state\ndata: {json.dumps(state)}\n\n"
            beat += 1
            if beat % 25 == 0:
                yield ": keepalive\n\n"
            await asyncio.sleep(0.6)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
