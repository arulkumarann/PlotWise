"""A lead with a pin -> an EC analysis around it -> a class.

The analysis is the same one you can start by hand: nearby TNRERA layouts picked by the rules in Settings, then the usual
prepare -> run pipeline. Run from a lead, both steps happen in one go (you still type every CAPTCHA). Nothing here sends a message.
"""
from __future__ import annotations

from typing import Any, Callable

from sqlalchemy import func

from ..db import session_scope
from ..models import Analysis, ECTask, Layout, Lead, LeadDeleted, ReraProject
from ..progress import emit
from ..settings_schema import effective
import time

from . import ec_gaps, lead_class, lead_log, lead_text, maplink, pipeline, tnrera

# ec_status values: none (no pin yet) is shown as no_pin
ACTIVE = ("preparing", "running")
OUTSIDE = "The pin is outside Tamil Nadu: EC searches only cover Tamil Nadu"
_PIN_TRY: dict[str, float] = {}  # lead id -> when its map link was last tried
PIN_RETRY_S = 20 * 60
PIN_MAX_TRIES = 6  # a link that keeps failing is given up on (about 2 hours); the lead says why and you paste a pin or coordinates
_PIN_FAILS: dict[str, int] = {}
NOTE_PIN = "Map link problem: "


def in_tn(lat: float | None, lon: float | None) -> bool:
    b = maplink.TN_BOUNDS
    return lat is not None and lon is not None and b[0] <= lat <= b[1] and b[2] <= lon <= b[3]
START_FROM = ("none", "no_pin", "queued", "failed", "review")  # statuses a (re)start is allowed from


def _place(L: Lead) -> str:
    t = (L.land_details or "").strip()
    return (t[:60] + "…") if len(t) > 60 else t


_QUIET = ("Lead not found", "An analysis is already running for this lead", "This analysis is already running")


def _new_layout(aid: str, sort: int, km: float, p: ReraProject) -> Layout:
    f = tnrera.rera_to_layout_fields(p)
    lay = Layout(analysis_id=aid, sort=sort, role="peer", source="rera", distance_km=km, project_name=f["project_name"], developer=f["developer"],
                 village=f["village"], taluk=f["taluk"], district=f["district"], rera_no=p.reg_no, lat=p.lat, lon=p.lon,
                 survey_numbers=f["survey_numbers"])
    lay.provenance = {k: {"source": "rera"} for k in ("project_name", "developer", "village", "taluk", "district", "rera_no", "lat", "lon",
                                                      "survey_numbers") if getattr(lay, k)}
    return lay


def missing_layouts(lays: list[Layout], rows: list[tuple[float, ReraProject]], picks: set[str]) -> list[tuple[float, ReraProject]]:
    """The nearby layouts Settings picks that this analysis does not have yet (registered since, or left out by an older rule)."""
    have = {l.rera_no for l in lays if l.rera_no}
    return [(d, p) for d, p in rows if p.reg_no in picks and p.reg_no not in have]


def add_missing(db, a: Analysis, s: dict[str, Any]) -> int:
    """Bring an analysis up to date with the layouts around its land: new ones are added, none is removed (their ECs are paid for in
    CAPTCHAs), and all are put in order of distance, which is what the letters A, B, C follow. Returns how many were added."""
    lays = db.query(Layout).filter_by(analysis_id=a.id).order_by(Layout.sort).all()
    rows, picks = tnrera.pick(db, a.subject_lat, a.subject_lon, float(s["layouts.default_radius_km"]), s)
    new = missing_layouts(lays, rows, picks)
    for d, p in new:
        lay = _new_layout(a.id, 0, d, p)
        db.add(lay)
        lays.append(lay)
    order_by_distance(lays)
    db.flush()
    return len(new)


def order_by_distance(lays: list[Layout]) -> None:
    """The subject land first, then the layouts from the nearest to the farthest (those without a location last)."""
    for i, l in enumerate(sorted(lays, key=lambda l: (l.role != "subject", l.distance_km is None, l.distance_km or 0.0, l.sort))):
        l.sort = i


def start_ec(lead_id: str, start_job: Callable[[str, Callable], bool] | None = None, fresh: bool = False) -> tuple[bool, str]:
    """Create the analysis for a lead and start it, or run its analysis again (only the failed searches; fresh = all of them).
    Returns (started, message). A refusal is written to the Activity log."""
    ok, msg = _start_ec(lead_id, start_job, fresh)
    if not ok and msg not in _QUIET:
        with session_scope() as db:
            L = db.get(Lead, lead_id)
            who = _who(L) if L else "lead"
        lead_log.log("ec", f"{who}: EC analysis not started: {msg}", "warn", lead_id)
    return ok, msg


def _start_ec(lead_id: str, start_job: Callable[[str, Callable], bool] | None = None, fresh: bool = False) -> tuple[bool, str]:
    start_job = start_job or (lambda aid, fn: pipeline.jobs.start(aid, fn))
    with session_scope() as db:
        L = db.get(Lead, lead_id)
        if L is None:
            return False, "Lead not found"
        if L.ec_status in ACTIVE:
            return False, "An analysis is already running for this lead"
        if L.lat is None or L.lon is None:
            L.ec_status, L.ec_note = "no_pin", "Add the pin location first"
            return False, L.ec_note
        if not in_tn(L.lat, L.lon):
            L.ec_status, L.ec_note = "no_pin", OUTSIDE
            return False, OUTSIDE
        old = db.get(Analysis, L.analysis_id) if L.analysis_id else None
        if old is not None and old.subject_lat is not None and old.subject_lon is not None \
                and tnrera.haversine_km(old.subject_lat, old.subject_lon, L.lat, L.lon) > 0.15:
            old = None  # the pin moved: the nearby layouts are different, so this needs a new analysis (the old one stays as a record)
        if old is not None:  # run the same analysis again: finished EC searches are reused, nothing is created twice
            old.status, old.error, old.then_run, old.restarts = "preparing", "", True, 0
            L.ec_status, L.ec_note, L.ec_hold, L.classified_at = "preparing", "", False, None
            if L.class_by != "manual":
                L.lead_class, L.class_reason, L.class_metrics = "", "", {}
            added = add_missing(db, old, effective(db))
            aid, n = old.id, db.query(Layout).filter_by(analysis_id=old.id, enabled=True).count()
            again, again_who = True, _who(L)
        else:
            again, again_who, added = False, "", 0
    if again:
        if fresh:
            pipeline.forget_searches(aid)
        if not start_job(aid, lambda ev: pipeline.prepare_then_run(aid, ev)):
            return False, "This analysis is already running"
        new = f", {added} of them new" if added else ""
        lead_log.log("ec", f"{again_who}: EC analysis started again with {n} layouts{new} (finished searches are reused)", "ok", lead_id)
        return True, f"Started again: {n} layouts{new}"
    with session_scope() as db:
        L = db.get(Lead, lead_id)
        s = effective(db)
        if not db.query(func.count(ReraProject.reg_no)).scalar():
            L.ec_status, L.ec_note = "failed", "The TNRERA list is not downloaded yet: open the Data page and sync it"
            return False, L.ec_note
        radius = float(s["layouts.default_radius_km"])
        rows, picks = tnrera.pick(db, L.lat, L.lon, radius, s)
        chosen = [(d, p) for d, p in rows if p.reg_no in picks]
        if not chosen:
            L.ec_status = "failed"
            L.ec_note = (f"No registered layouts within {radius:g} km passed the rules in Settings, "
                         "Nearby layouts. Widen the radius or relax the rules, then try again")
            return False, L.ec_note
        who = _who(L)
        a = Analysis(name=f"Lead: {lead_text.title(L)}"[:190], subject_name=_place(L), subject_lat=L.lat, subject_lon=L.lon, radius_km=radius,
                     status="preparing", then_run=True)
        db.add(a)
        db.flush()
        for i, (d, p) in enumerate(chosen):
            db.add(_new_layout(a.id, i, d, p))
        L.analysis_id, L.ec_status, L.ec_note, L.ec_hold = a.id, "preparing", "", False
        _no_class(L)
        aid, n = a.id, len(chosen)
    emit(aid, "", f"Analysis created from a WhatsApp lead with {n} nearby layouts")
    if not start_job(aid, lambda ev: pipeline.prepare_then_run(aid, ev)):
        return False, "This analysis is already running"
    lead_log.log("ec", f"{who}: EC analysis started with {n} nearby layouts. Open the lead to type its CAPTCHAs", "ok", lead_id)
    return True, f"Started: {n} nearby layouts"


def _no_class(L: Lead) -> None:
    L.lead_class, L.class_by, L.class_reason, L.class_metrics, L.classified_at = "", "", "", {}, None


def _detach(L: Lead) -> None:
    """A lead as it was before its analysis: what was read from the chat or typed stays, the analysis and the class are gone."""
    L.analysis_id, L.ec_status, L.ec_note, L.ec_hold = "", "none", "", True
    _no_class(L)


CLEARED = {"ec": "the EC run was deleted", "web": "the website prices were deleted", "all": "reset, its EC analysis, website prices and class are gone"}


def clear(lead_id: str, what: str) -> tuple[bool, str]:
    """Delete a part of what was worked out for a lead: "ec" = its EC run, "web" = what websites said, "all" = both and the class.
    The lead itself, its chat and what a person typed stay. Returns (done, message)."""
    if what not in CLEARED:
        return False, "Choose what to delete: the EC run, the website prices or both"
    notes: list = []
    with session_scope() as db:
        L = db.get(Lead, lead_id)
        if L is None:
            return False, "Lead not found"
        a = db.get(Analysis, L.analysis_id) if L.analysis_id else None
        if a is None and what != "all":
            return False, "There is no analysis to delete from"
        s = effective(db, a.overrides if a else None)
        who = _who(L)
        if what == "all":
            shared = a is not None and db.query(Lead).filter(Lead.analysis_id == a.id, Lead.id != L.id).count() > 0
            _detach(L)
            _sync(db, L)
            db.commit()
            if a is not None and not shared:
                pipeline.delete_analysis(db, a)  # stops it first if it runs
        else:
            if pipeline.jobs.running(a.id):
                return False, "This analysis is running. Stop it on its own page first, or reset the whole lead"
            if what == "ec":
                pipeline.delete_ec_run(db, a)
            else:
                pipeline.delete_web_run(db, a, s)
            for x in db.query(Lead).filter(Lead.analysis_id == a.id).all():
                if what == "ec":
                    x.ec_status, x.ec_note, x.ec_hold = "queued", "", True
                    if x.class_by != "manual":
                        _no_class(x)
                if x.ec_status == "review":
                    lead_class.classify_lead(db, x, explain=lambda _p, _m: "")  # the rule's own words: nothing for Gemini to explain
                else:  # no class without an EC run, but the website prices there are stay on the page
                    x.class_metrics = {"bench": lead_class.benchmark(db.query(Layout).filter_by(analysis_id=a.id).all(), s, None, a.area_price)}
        notes.append(f"{who}: {CLEARED[what]}")
    for n in notes:
        lead_log.log("ec", n, "info", lead_id)
    return True, {"ec": "The EC run is deleted. Website prices are kept", "web": "The website prices are deleted. The EC run is kept",
                  "all": "The lead is reset. Its details and the chat are kept"}[what]


def delete_leads(ids: list[str], with_analysis: bool = False) -> dict[str, int]:
    """Delete leads for good (the WhatsApp chat itself stays). Their EC analyses stay too unless with_analysis=True."""
    n = done = 0
    with session_scope() as db:
        leads = db.query(Lead).filter(Lead.id.in_(ids)).all() if ids else []
        aids = {L.analysis_id for L in leads if L.analysis_id}
        for L in leads:
            db.add(LeadDeleted(contact=L.contact, evidence=list(L.evidence or []), edited=list(L.edited or []), land_details=L.land_details,
                               deal_type=L.deal_type, extent_sqft=L.extent_sqft, lat=L.lat, lon=L.lon))
            db.delete(L)
            n += 1
        db.flush()
        shared = {a for (a,) in db.query(Lead.analysis_id).filter(Lead.analysis_id.in_(aids)).all()} if aids else set()
    if with_analysis:
        for aid in aids - shared:
            with session_scope() as db:
                a = db.get(Analysis, aid)
                if a is not None:
                    pipeline.delete_analysis(db, a)
                    done += 1
    if n:
        lead_log.log("system", f"{n} lead(s) deleted" + (f" with {done} EC analysis(es)" if done else ""))
    return {"deleted": n, "analyses": done}


def _who(L: Lead) -> str:
    """How a lead is named in the Activity log: the land, and who sent it (never the whole number)."""
    return f"{lead_text.with_size(L)} ({(L.mediator_name or '').strip() or '…' + (L.mobile or '')[-4:]})"


def name_by_land() -> int:
    """Analyses that were named after the broker, or after the size and the area, are renamed after the area. A name somebody typed is left alone."""
    n = 0
    with session_scope() as db:
        for L in db.query(Lead).filter(Lead.analysis_id != "").all():
            a = db.get(Analysis, L.analysis_id)
            old, new = {f"Lead: {x}"[:190] for x in (L.mediator_name or L.mobile or "lead", lead_text.with_size(L))}, f"Lead: {lead_text.title(L)}"[:190]
            if a is not None and a.name in old and a.name != new:
                a.name = new
                n += 1
    return n


def sync_lead(db, L: Lead, explain=None, notes: list | None = None) -> bool:
    """Bring a lead's EC state in line with its analysis, and classify it when the analysis is finished. True if anything changed.
    Lines for the Activity log are added to `notes` (the caller writes them after its transaction ends)."""
    status0 = L.ec_status
    changed = _sync(db, L, explain)
    if notes is not None and L.ec_status != status0:
        if L.ec_status == "review":
            notes.append(("ec", f"{_who(L)}: EC analysis finished, class {lead_class.label(L)}" + (f" ({L.class_reason[:120]})" if L.class_reason else ""), "ok", L.id))
        elif L.ec_status == "failed":
            notes.append(("ec", f"{_who(L)}: EC analysis needs attention: {(L.ec_note or '')[:160]}", "warn", L.id))
    return changed


def _sync(db, L: Lead, explain=None) -> bool:
    before = (L.ec_status, L.ec_note, L.lead_class, L.class_reason)
    if not L.analysis_id:
        pinned = L.lat is not None and L.lon is not None
        want = "queued" if pinned and in_tn(L.lat, L.lon) else "no_pin"
        if want == "queued":
            note = ""
        elif pinned:
            note = OUTSIDE
        elif L.pin_options:
            note = f"{len(L.pin_options)} locations were sent together: choose the right one"
        elif L.pin_url and (L.ec_note or "").startswith(NOTE_PIN):
            note = L.ec_note  # why the link could not be read (kept until it is)
        elif L.pin_url:
            note = "The map link has not been read yet"
        else:
            note = "Add the pin location to start the EC analysis"
        if L.ec_status in ("none", "no_pin", "queued") and (L.ec_status != want or L.ec_note != note):
            L.ec_status, L.ec_note = want, note
        return before != (L.ec_status, L.ec_note, L.lead_class, L.class_reason)
    a = db.get(Analysis, L.analysis_id)
    if a is None:  # the analysis was deleted
        _detach(L)
        _sync(db, L)
        return True
    live = pipeline.jobs.running(a.id)
    st = a.status
    if st in ("preparing", "running") or (st == "plan_ready" and live):
        L.ec_status, L.ec_note = ("preparing" if st == "preparing" else "running"), ""
    elif st in ("review", "done"):
        L.ec_status, L.ec_note = "review", ""
        if L.classified_at is None and L.class_by != "manual":
            lead_class.classify_lead(db, L, explain)
    elif st == "plan_ready":  # the run ended without EC data (all searches skipped or failed)
        L.ec_status = "failed"
        tasks = db.query(ECTask).filter(ECTask.analysis_id == a.id, ECTask.status != "split").all()
        L.ec_note = f"No EC came in: {ec_gaps.why_nothing(tasks)}. Press Retry to search again"
    elif st in ("failed", "cancelled"):
        L.ec_status, L.ec_note = "failed", (a.error or "The analysis was cancelled")[:300]
    elif st == "draft":
        L.ec_status = "queued"
    return before != (L.ec_status, L.ec_note, L.lead_class, L.class_reason)


def resolve_pins(resolver=maplink.pin_for, now_s=None) -> int:
    """Leads that have a map link but no coordinates yet (the link could not be opened when the chat was read): try again,
    at most once every 20 minutes per lead. Returns how many got a pin."""
    now_s = time.time() if now_s is None else now_s
    got = 0
    notes: list = []
    with session_scope() as db:
        for L in db.query(Lead).filter(Lead.archived.is_(False), Lead.pin_url != "", Lead.lat.is_(None)).all():
            last = _PIN_TRY.get(L.id)
            if "lat" in (L.edited or []) or (last is not None and now_s - last < PIN_RETRY_S):
                continue
            _PIN_TRY[L.id] = now_s
            pin, _link, why = resolver(L.pin_url)
            if pin is not None:
                L.lat, L.lon, L.pin_source = pin.lat, pin.lon, "link"
                got += 1
                _PIN_FAILS.pop(L.id, None)
                notes.append(("pin", f"{_who(L)}: map link opened, pin saved ({pin.lat:.4f}, {pin.lon:.4f})" + ("" if pin.in_tn else ", outside Tamil Nadu"), "ok" if pin.in_tn else "warn", L.id))
            else:
                why = why or "no coordinates found in the link"
                fails = _PIN_FAILS[L.id] = _PIN_FAILS.get(L.id, 0) + 1
                permanent = why.startswith(maplink.NOT_A_PIN)
                giving_up = permanent or fails >= PIN_MAX_TRIES
                if giving_up:
                    _PIN_TRY[L.id] = float("inf")  # no more tries (until the service restarts)
                L.ec_note = NOTE_PIN + why + (". Paste the coordinates or another map link on the lead page" if giving_up else ". It will be tried again")
                tail = "Paste a pin or coordinates on the lead page." if giving_up else f"Will try again in {PIN_RETRY_S // 60} min"
                notes.append(("pin", f"{_who(L)}: map link could not be read: {why}. {tail}", "warn", L.id))
    for kind, msg, level, ref in notes:
        lead_log.log(kind, msg, level, ref)
    return got


def tick(explain=None, start_job=None) -> dict[str, int]:
    """One pass of the worker: sync every lead, and in 'auto' mode start queued leads up to the parallel limit."""
    changed = started = 0
    notes: list = []
    with session_scope() as db:
        s = effective(db)
        leads = db.query(Lead).all()
        for L in leads:
            changed += 1 if sync_lead(db, L, explain, notes) else 0
        active = sum(1 for L in leads if L.ec_status in ACTIVE)
        auto = s["leads.ec_mode"] == "auto"
        room = max(0, int(s["leads.max_parallel_ec"]) - active)
        queue = [L.id for L in sorted((x for x in leads if x.ec_status == "queued" and not x.analysis_id and not x.ec_hold), key=lambda x: x.created_at)] if auto else []
    for kind, msg, level, ref in notes:
        lead_log.log(kind, msg, level, ref)
    for lid in queue[:room]:
        ok, _ = start_ec(lid, start_job)
        started += 1 if ok else 0
    return {"changed": changed, "started": started}
