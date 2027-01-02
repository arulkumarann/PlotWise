"""Leads: the WhatsApp land offers as a sheet and a dashboard. Behind the shared login. Nothing here sends a WhatsApp message."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..config import env
from ..db import get_db
from ..models import Analysis, ECTask, Layout, Lead, LeadLog, ReraProject, WaContact, WaMessage, now
from ..serialize import row, rows
from ..services.excel_export import marks
from ..services import ec_gaps, final_excel, lead_class, lead_doubles, lead_ec, lead_extract, lead_fields as F, lead_text, lead_worker, leads_excel, maplink, others, pace, pipeline, plan_check, tnrera, wa_media, websearch
from ..settings_schema import effective

router = APIRouter(prefix="/api/leads", tags=["leads"])

CLASSES = ("good", "mid", "avg", "bad")  # shown as Best, Economical, Average, Not feasible
CLASS_INPUTS = {"deal_type", "ask_per_sqft", "landowner_share_pct", "road_width", "price_terms", "land_extent", "extent_sqft"}  # what the class is worked out from
SHEET_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class LeadPatch(BaseModel):
    model_config = {"extra": "ignore"}
    mediator_name: str | None = None
    mobile: str | None = None
    party_type: str | None = None
    mode: str | None = None
    deal_type: str | None = None
    land_extent: str | None = None
    place: str | None = None
    land_details: str | None = None
    road_width: str | None = None
    frontage: str | None = None
    price_terms: str | None = None
    pin_url: str | None = None
    vc_remarks: str | None = None
    meeting_schedule: str | None = None
    notes: str | None = None
    extent_sqft: float | None = None
    ask_per_sqft: float | None = None
    landowner_share_pct: float | None = None
    advance_inr: float | None = None
    lat: float | None = None
    lon: float | None = None
    archived: bool | None = None


class DeleteIn(BaseModel):
    ids: list[str]
    with_analysis: bool = False


class ClearIn(BaseModel):
    what: str  # ec = the EC run, web = the website prices, all = both and the class


class ClassIn(BaseModel):
    cls: str  # good | mid | bad | auto
    reason: str = ""


def _get(db: Session, lid: str) -> Lead:
    L = db.get(Lead, lid)
    if not L:
        raise HTTPException(404, "Lead not found")
    return L


def _unfinished(db: Session, aids: list[str]) -> dict[str, int]:
    """How many EC searches of each analysis did not finish (what Retry would repeat)."""
    if not aids:
        return {}
    q = db.query(ECTask.analysis_id, func.count(ECTask.id)).filter(ECTask.analysis_id.in_(aids), ECTask.status.in_(("failed", "skipped")))
    return dict(q.group_by(ECTask.analysis_id).all())


def _out(L: Lead, s: dict[str, Any], a: Analysis | None = None, unfinished: int = 0, doubles: list[Any] | None = None) -> dict[str, Any]:
    d = row(L, exclude=("evidence", "class_metrics"))
    d["title"], d["title_size"] = lead_text.title(L), lead_text.with_size(L)
    d["doubles"] = [{"id": o.id, "title": lead_text.title(o), "from": lead_doubles.who(o), "analysed": o.ec_status == "review"} for o in doubles or []]
    d["unfinished_searches"] = unfinished
    d["price_source"] = ((L.class_metrics or {}).get("bench") or {}).get("price_source", "")
    d["class_label"] = lead_class.label(L)
    d["needed"] = (L.class_metrics or {}).get("needed")  # no known plot price: what plots would have to sell at for each level
    d["repeat"] = (L.offer_count or 1) >= int(s["leads.repeat_min"])
    d["pin_link"] = leads_excel.pin_link(L)
    d["analysis_status"] = a.status if a else ""
    d["analysis_progress"] = a.progress if a else 0.0
    d["pin_options"] = L.pin_options or []
    d["pin_moved"] = bool(a and None not in (a.subject_lat, a.subject_lon, L.lat, L.lon) and tnrera.haversine_km(a.subject_lat, a.subject_lon, L.lat, L.lon) > 0.15)
    d["needs"] = (L.class_metrics or {}).get("needs", "")
    d["ratio_pct"] = (L.class_metrics or {}).get("ratio_pct")  # JV only
    d["profit"] = (L.class_metrics or {}).get("profit")  # outright only: cost, selling price, profit %, highest land price per level
    d["pace"] = (L.class_metrics or {}).get("pace")
    d["price_error"] = (((L.class_metrics or {}).get("bench") or {}).get("web") or {}).get("error", "")  # why websites could not be read
    d["market_ppsf"] = ((L.class_metrics or {}).get("bench") or {}).get("market_ppsf")
    return d


def _analyses(db: Session, leads: list[Lead]) -> dict[str, Analysis]:
    ids = {L.analysis_id for L in leads if L.analysis_id}
    return {a.id: a for a in db.query(Analysis).filter(Analysis.id.in_(ids)).all()} if ids else {}


def _query(db: Session, cls: str | None, status: str | None, deal: str | None, q: str | None, archived: bool):
    qs = db.query(Lead).filter(Lead.archived.is_(archived))
    if cls:
        qs = qs.filter(Lead.lead_class == ("" if cls == "none" else cls))
    if status:
        qs = qs.filter(Lead.ec_status == status)
    if deal:
        qs = qs.filter(Lead.deal_type == ("" if deal == "unknown" else deal))
    if q:
        like = f"%{q.strip()}%"
        qs = qs.filter(or_(Lead.mediator_name.ilike(like), Lead.mobile.ilike(like), Lead.place.ilike(like), Lead.land_details.ilike(like), Lead.price_terms.ilike(like),
                           Lead.land_extent.ilike(like), Lead.notes.ilike(like)))
    return qs.order_by(func.coalesce(Lead.last_msg_at, Lead.created_at).desc(), Lead.created_at.desc())


# ------------------------------------------------------------------ list, summary, extract (before /{lid})
@router.get("")
def list_leads(cls: str | None = None, status: str | None = None, deal: str | None = None, q: str | None = None,
               archived: bool = False, db: Session = Depends(get_db)):
    s = effective(db)
    leads = _query(db, cls, status, deal, q, archived).all()
    an = _analyses(db, leads)
    bad = _unfinished(db, list(an))
    same = lead_doubles.of_all(db)
    return [_out(L, s, an.get(L.analysis_id), bad.get(L.analysis_id, 0), same.get(L.id)) for L in leads]


@router.get("/summary")
def summary(db: Session = Depends(get_db)):
    s = effective(db)
    live = db.query(Lead).filter(Lead.archived.is_(False))
    by_class = {k or "none": n for k, n in live.with_entities(Lead.lead_class, func.count(Lead.id)).group_by(Lead.lead_class).all()}
    by_ec = {k or "none": n for k, n in live.with_entities(Lead.ec_status, func.count(Lead.id)).group_by(Lead.ec_status).all()}
    by_deal = {k or "unknown": n for k, n in live.with_entities(Lead.deal_type, func.count(Lead.id)).group_by(Lead.deal_type).all()}
    week = now() - timedelta(days=7)
    pending = db.query(func.count(func.distinct(WaMessage.contact))).filter(WaMessage.extract_status == "pending").scalar() or 0
    return {
        "total": live.count(), "by_class": by_class, "by_ec": by_ec, "by_deal": by_deal,
        "repeat": live.filter(Lead.offer_count >= int(s["leads.repeat_min"])).count(),
        "new_week": live.filter(Lead.created_at >= week).count(),
        "archived": db.query(Lead).filter(Lead.archived.is_(True)).count(),
        "pending_senders": pending,
        "extract": {**lead_extract.LAST, "gemini": env().has_gemini, "auto": bool(s["leads.auto_extract"])},
        "ec_mode": s["leads.ec_mode"], "max_parallel_ec": s["leads.max_parallel_ec"],
        "rera_layouts": db.query(func.count(ReraProject.reg_no)).scalar() or 0,
        "messages": db.query(func.count(WaMessage.id)).scalar() or 0,
        "media": wa_media.counts(),
        "web_error": websearch.account_error(websearch.chain(s)),  # the search account itself: no credit or a wrong key
        "worker": {"alive": lead_worker.alive(), "enabled": env().lead_worker, **{k: lead_worker.STATE[k] for k in ("started_at", "last_pass_at", "passes", "last_error")}},
    }


@router.post("/extract")
def extract_now(db: Session = Depends(get_db)):
    """Read the senders who have new messages. Runs in the background; poll /summary for 'extract'."""
    if not env().has_gemini:
        raise HTTPException(400, "GEMINI_API_KEY is not set on the server")
    if lead_extract.LAST["running"]:
        raise HTTPException(409, "Already reading messages: the progress bar shows how far it is")
    pending = lead_extract.pending_contacts(db)
    if not pending:
        return {"ok": True, "pending": 0}
    if not pipeline.jobs.start("leads:extract", lambda _ev: lead_extract.run(force=True)):
        raise HTTPException(409, "Already reading messages: the progress bar shows how far it is")
    return {"ok": True, "pending": len(pending)}


@router.get("/log")
def activity(kind: str | None = None, level: str | None = None, limit: int = 200, since: int = 0, db: Session = Depends(get_db)):
    """The Activity log, newest first: what reading, media, pin and EC steps have done (and why they failed)."""
    q = db.query(LeadLog).filter(LeadLog.id > since)
    if kind:
        q = q.filter(LeadLog.kind == kind)
    if level:
        q = q.filter(LeadLog.level == level)
    return [{"id": r.id, "ts": r.ts.isoformat(), "kind": r.kind, "level": r.level, "message": r.message, "ref": r.ref}
            for r in q.order_by(LeadLog.id.desc()).limit(max(1, min(limit, 1000))).all()]


@router.get("/preview")
def preview(cls: str | None = None, status: str | None = None, deal: str | None = None, q: str | None = None, db: Session = Depends(get_db)):
    s = effective(db)
    return leads_excel.sheet(_query(db, cls, status, deal, q, False).all(), int(s["leads.repeat_min"]), lead_doubles.of_all(db))


@router.get("/export.xlsx")
def export(cls: str | None = None, status: str | None = None, deal: str | None = None, q: str | None = None, db: Session = Depends(get_db)):
    s = effective(db)
    data = leads_excel.build(_query(db, cls, status, deal, q, False).all(), int(s["leads.repeat_min"]), lead_doubles.of_all(db))
    name = f"PlotWise-leads-{datetime.now():%Y-%m-%d}.xlsx"
    return Response(data, media_type=SHEET_MIME, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/final.xlsx")
def final():
    """Excel 2: every analysed lead with its nearby layouts, in one file."""
    name = f"PlotWise-final-{datetime.now():%Y-%m-%d}.xlsx"
    return Response(final_excel.build(), media_type=SHEET_MIME, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ one lead
def _layout(l: Layout, per_month: float | None, problems: list[dict[str, str]], gaps: list[dict[str, Any]]) -> dict[str, Any]:
    m = l.metrics or {}
    known = bool(m) and not m.get("no_data")
    prov = lambda k: (l.provenance or {}).get(k) or {}  # noqa: E731
    return {"id": l.id, "name": l.project_name, "developer": l.developer, "distance_km": l.distance_km, "units": l.launched_units, "registered": m.get("since") or (l.launch_date.isoformat() if l.launch_date else None),
            "sold": m.get("total_sold") if known else None, "unsure": bool(m.get("unsure") or (known and m.get("partial"))), "left_out": m.get("left_out") or {}, "per_month": per_month,
            "current_bsp": l.current_bsp, "last_sale": m.get("last_sale"), "problems": problems, "gaps": gaps, "no_portal_data": bool(m.get("no_portal_data")), "role": l.role, "lat": l.lat, "lon": l.lon,
            "other": l.source if l.other_key else "", "price_only": bool(l.other_key and not l.survey_numbers),
            "about_km": prov("lat").get("about_km") if l.other_key else None,
            "year": l.launch_date.year if l.launch_date and prov("launch_date").get("year_only") else None}  # other: not on TNRERA's list, known from "cmda" or "web"


NEARBY_ROWS = 60


@router.get("/{lid}/nearby")
def nearby(lid: str, db: Session = Depends(get_db)):
    """Every layout registered near the pin since the first year (Settings), nearest first: which ones are in the EC analysis (with their
    letter), which would be added by running it again, and the registrations of the same villages that have no map location."""
    L = _get(db, lid)
    s = effective(db)
    out: dict[str, Any] = {"from_year": int(s["nearby.from_year"]), "radius_km": float(s["layouts.default_radius_km"]), "max": int(s["nearby.max_layouts"]), "min_plots": int(s["nearby.min_plots"]),
                           "total": 0, "new": 0, "rows": [], "unplaced": [], "unplaced_total": 0,
                           "max_other": int(s["nearby.max_other"]), "others": [], "others_total": 0}
    if L.lat is None or L.lon is None:
        return out
    lays = db.query(Layout).filter_by(analysis_id=L.analysis_id).order_by(Layout.sort).all() if L.analysis_id else []
    letter = marks(lays)
    mine = {l.rera_no: l for l in lays if l.rera_no}
    rows, picks = tnrera.pick(db, L.lat, L.lon, out["radius_km"], s)

    def item(p: ReraProject, km: float | None = None) -> dict[str, Any]:
        l = mine.get(p.reg_no)
        return {"reg_no": p.reg_no, "name": tnrera.display_name(p), "developer": tnrera.developer(p.promoter), "plots": p.plots, "registered": p.reg_date.isoformat() if p.reg_date else None,
                "village": p.village, "distance_km": km, "lat": p.lat, "lon": p.lon, "mark": letter.get(l.id, "") if l else "", "state": "in" if l else "new" if p.reg_no in picks else ""}

    loose = tnrera.unplaced(db, rows, out["from_year"])
    out.update(total=len(rows), new=len(lead_ec.missing_layouts(lays, rows, picks)) if lays else 0, rows=[item(p, d) for d, p in rows[:NEARBY_ROWS]],
               unplaced=[item(p) for p in loose[:NEARBY_ROWS]], unplaced_total=len(loose))
    if out["max_other"] > 0:
        found = others.nearby(db, L.lat, L.lon, out["radius_km"], s)
        ours = {l.other_key: l for l in lays if l.other_key}
        out.update(others_total=len(found), others=[
            {"reg_no": o.key, "name": others.label(o), "developer": o.developer, "plots": o.plots, "registered": o.approved.isoformat() if o.approved else None, "year": o.year,
             "village": o.village, "distance_km": km, "about_km": o.about_km, "lat": o.lat, "lon": o.lon, "source": o.source, "url": o.url, "surveys": len(o.survey_numbers or []), "price": o.price, "price_url": o.price_url,
             "mark": letter.get(ours[o.key].id, "") if o.key in ours else "", "state": "in" if o.key in ours else ""} for km, o in found[:NEARBY_ROWS]])
    return out


@router.get("/{lid}")
def detail(lid: str, db: Session = Depends(get_db)):
    L = _get(db, lid)
    s = effective(db)
    a = db.get(Analysis, L.analysis_id) if L.analysis_id else None
    ev = set(L.evidence or [])
    msgs = db.query(WaMessage).filter_by(contact=L.contact).order_by(WaMessage.ts, WaMessage.created_at).all()
    contact = db.get(WaContact, L.contact)
    analysis = None
    if a:
        lays = db.query(Layout).filter_by(analysis_id=a.id, enabled=True).order_by(Layout.sort).all()
        tasks = db.query(ECTask).filter_by(analysis_id=a.id).all()
        live = pipeline.jobs.running(a.id)
        monthly = pace.nearby([l for l in lays if l.role != "subject"], date.today(), int(s["leads.pace_months"]))
        analysis = {
            "id": a.id, "name": a.name, "status": a.status, "stage": a.stage, "progress": a.progress, "error": a.error,
            "radius_km": a.radius_km, "running": live,
            "layouts": [_layout(l, monthly["per_layout"].get(l.id), plan_check.problems(db, l), [] if live else ec_gaps.of_layout(l, tasks)) for l in lays],
            "series": [],  # read by pages that were open before the monthly update; can go once they are closed
            "monthly": {k: v for k, v in monthly.items() if k != "per_layout"},
        }
    return {
        "lead": _out(L, s, a, _unfinished(db, [a.id]).get(a.id, 0) if a else 0, lead_doubles.of_all(db).get(L.id)), "bench": (L.class_metrics or {}).get("bench"), "facts": (L.class_metrics or {}).get("facts") or [],
        "analysis": analysis,
        "contact": {"wa_id": L.contact, "profile_name": contact.profile_name if contact else "", "book_name": contact.book_name if contact else ""},
        "messages": [{"id": m.id, "direction": m.direction, "ts": m.ts.isoformat(), "type": m.type, "text": m.text, "lat": m.lat, "lon": m.lon,
                      "media_status": m.media_status, "media_mime": m.media_mime, "media_error": m.media_error if m.media_status == "failed" else "",
                      "media_url": f"/api/whatsapp/media/{m.id}" if m.media_status == "ok" else "", "evidence": m.id in ev} for m in msgs],
        "classes": [{"cls": k, "label": lead_class.LABEL[k], "fill": leads_excel.FILL[k]} for k in (*CLASSES, "")],
    }


@router.patch("/{lid}")
def patch(lid: str, body: LeadPatch, db: Session = Depends(get_db)):
    L = _get(db, lid)
    s = effective(db)
    data = body.model_dump(exclude_unset=True)
    edited = set(L.edited or [])
    warnings: list[str] = []
    old_pin = (L.lat, L.lon)
    for k, v in data.items():
        if k == "archived":
            L.archived = bool(v)
            continue
        if isinstance(v, str):
            v = " ".join(v.split()) if k not in ("land_details", "price_terms", "vc_remarks", "notes") else v.strip()
        setattr(L, k, v)
        if k in lead_extract.AUTO_FIELDS:
            edited.add(k)
    # numbers that follow from text the person edited (unless they typed the number too)
    if "land_extent" in data and "extent_sqft" not in data:
        sq = F.parse_extent(L.land_extent)
        if sq:
            L.extent_sqft = sq
            edited.add("extent_sqft")
        elif L.land_extent:
            warnings.append("Could not read the land extent as acres, cents, grounds or sqft: type the size in sqft")
    if ("price_terms" in data or "extent_sqft" in data or "land_extent" in data or "deal_type" in data) and "ask_per_sqft" not in data and "landowner_share_pct" not in data:
        ratio = F.parse_ratio(L.price_terms)
        ask, adv = F.parse_price(L.price_terms, L.extent_sqft)
        if "price_terms" in data and not L.deal_type and "deal_type" not in data:
            L.deal_type = "JV" if ratio else ("OR" if ask else "")
            edited.add("deal_type")
        if L.deal_type == "JV":
            share = F.landowner_share(ratio, str(s["leads.jv_ratio_order"]))
            if share is not None:
                L.landowner_share_pct = share
                edited.add("landowner_share_pct")
            L.ask_per_sqft = None
        elif ask:
            L.ask_per_sqft = ask
            edited.add("ask_per_sqft")
        if adv:
            L.advance_inr = adv
            edited.add("advance_inr")
        if "price_terms" in data and not (ask or ratio) and L.price_terms:
            warnings.append("Could not read a price or a ratio from that line: type the price per sqft")
    if "lat" in data or "lon" in data:
        if L.lat is not None and L.lon is not None:
            L.pin_source = "manual"
            edited.update(("lat", "lon", "pin_source"))
        else:
            warnings.append("Both latitude and longitude are needed")
    elif "pin_url" in data and L.pin_url:
        pin, link, note = maplink.pin_for(L.pin_url)
        if pin:
            L.lat, L.lon, L.pin_source = pin.lat, pin.lon, "link"
            edited.update(("lat", "lon", "pin_source"))
            if not pin.in_tn:
                warnings.append("That pin is outside Tamil Nadu: EC searches only cover Tamil Nadu")
        else:
            warnings.append(note or "Could not read coordinates from that link")
    if L.lat is not None and {"lat", "lon", "pin_url"} & set(data):
        L.pin_options = []  # a person chose
    L.edited = sorted(edited)
    if (L.lat, L.lon) != old_pin and L.analysis_id and L.ec_status not in lead_ec.ACTIVE:
        warnings.append("The pin changed: press Run EC to analyse the new place")
    if not L.analysis_id and L.ec_status in ("none", "no_pin", "queued"):
        L.ec_status = "queued" if L.lat is not None and L.lon is not None else "no_pin"
    affects_class = bool(set(data) & CLASS_INPUTS)  # remarks, meeting notes and the like leave the class (and Gemini's sentence) alone
    if affects_class and L.analysis_id and L.class_by != "manual" and L.ec_status == "review":
        lead_class.classify_lead(db, L, explain=lambda p, m: "")  # the rule text, no Gemini call on every edit
    db.commit()
    a = db.get(Analysis, L.analysis_id) if L.analysis_id else None
    return {"lead": _out(L, s, a), "warnings": warnings}


@router.post("/delete")
def delete_many(body: DeleteIn):
    """Delete several leads for good. The WhatsApp chats stay; the EC analyses go only with with_analysis."""
    return lead_ec.delete_leads(body.ids, body.with_analysis)


@router.delete("/{lid}")
def delete_one(lid: str, with_analysis: bool = False, db: Session = Depends(get_db)):
    _get(db, lid)
    db.close()
    return lead_ec.delete_leads([lid], with_analysis)


@router.post("/{lid}/clear")
def clear(lid: str, body: ClearIn, db: Session = Depends(get_db)):
    """Delete the EC run, the website prices, or everything that was worked out for the lead. The lead and its chat stay."""
    _get(db, lid)
    db.close()
    ok, msg = lead_ec.clear(lid, body.what)
    if not ok:
        raise HTTPException(409 if "running" in msg else 400, msg)
    return {"ok": True, "message": msg}


@router.post("/{lid}/ec")
def run_ec(lid: str, fresh: bool = False, db: Session = Depends(get_db)):
    """Start the lead's EC analysis, or run it again: only failed searches repeat, unless fresh=true."""
    _get(db, lid)
    db.close()
    ok, msg = lead_ec.start_ec(lid, fresh=fresh)
    if not ok:
        raise HTTPException(409 if "already" in msg else 400, msg)
    return {"ok": True, "message": msg}


@router.post("/{lid}/class")
def set_class(lid: str, body: ClassIn, db: Session = Depends(get_db)):
    L = _get(db, lid)
    if body.cls == "auto":
        if not L.analysis_id:
            raise HTTPException(400, "There is no EC analysis yet to classify from")
        L.class_by = ""
        lead_class.classify_lead(db, L, force=True)
    elif body.cls in CLASSES:
        L.lead_class, L.class_by, L.classified_at = body.cls, "manual", now()
        L.class_reason = body.reason.strip() or "Set by hand"
    else:
        raise HTTPException(400, "cls must be good, mid, avg, bad or auto")
    db.commit()
    return {"lead": _out(L, effective(db), db.get(Analysis, L.analysis_id) if L.analysis_id else None)}
