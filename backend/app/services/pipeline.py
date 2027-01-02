"""Orchestrator. Two phases, each a background thread per analysis:

prepare:  layouts -> surveys -> plan          (ends in status `plan_ready`, you review the plan)
run:      ec_fetch -> parse -> enrich -> analyze -> export   (ends in status `review`)
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from urllib.parse import urlparse

from sqlalchemy import String, func

from ..config import env
from ..db import session_scope
from ..models import Analysis, AppSetting, CaptchaRequest, ECEntry, ECTask, Event, GeoVillage, Layout, Lead, OtherLayout, ReraProject, now
from ..progress import emit, set_progress
from ..settings_schema import effective
from . import ec_dates as D
from . import area_prices, ec_gaps, gemini, geo, lead_class, others, plain, plan_check, tngis, tnrera, websearch
from .analytics import COUNT_VERSION, apply_metrics, belongs, classify_first_sales, compute_metrics, fill_prices
from .captcha import broker
from .ec_parser import ParsedEC, parse_ec_pdf
from .excel_export import build_workbook
from .tamil import has_tamil
from .tnreginet import NO_DATA, ECRunOptions, ECRunSpec, run_ec_search

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class Cancelled(Exception):
    pass


# ====================================================================== job manager
class JobManager:
    def __init__(self) -> None:
        self._threads: dict[str, threading.Thread] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self.stopping = False  # the server is going down: work that ends now is not "cancelled", it goes on after the start

    def running(self, key: str) -> bool:
        with self._lock:
            t = self._threads.get(key)
            return bool(t and t.is_alive())

    def start(self, key: str, fn: Callable[[threading.Event], None]) -> bool:
        with self._lock:
            t = self._threads.get(key)
            if t and t.is_alive():
                return False
            ev = threading.Event()
            self._cancel[key] = ev
            t = threading.Thread(target=fn, args=(ev,), name=f"job-{key}", daemon=True)
            self._threads[key] = t
            t.start()
            return True

    def cancel(self, key: str) -> None:
        with self._lock:
            ev = self._cancel.get(key)
        if ev:
            ev.set()

    def stop_all(self) -> None:
        """The server is going down: let every job end at once instead of holding the restart up."""
        self.stopping = True
        with self._lock:
            events = list(self._cancel.values())
        for ev in events:
            ev.set()


jobs = JobManager()

# ====================================================================== data syncs
SYNC: dict[str, dict[str, Any]] = {
    "rera": {"running": False, "message": "", "updated": None, "error": ""},
    "geo": {"running": False, "message": "", "updated": None, "error": ""},
    "cmda": {"running": False, "message": "", "updated": None, "error": ""},
}
_sync_locks = {"rera": threading.Lock(), "geo": threading.Lock(), "cmda": threading.Lock()}


def _headless() -> bool:
    with session_scope() as db:
        return bool(effective(db)["browser.headless"])


_RERA_READ = "_rera_read_at"  # app_settings row: when the TNRERA list was last read (not a setting, so it never shows on the page)


def _old_years_missing(db) -> list[int]:
    have = {y for (y,) in db.query(ReraProject.year).filter(ReraProject.year.in_(tnrera.OLD_YEARS)).distinct()}
    return [y for y in tnrera.OLD_YEARS if y not in have]


def sync_rera(progress: Callable[[str], None] | None = None, years: list[str] | None = None) -> int:
    """Read TNRERA's list into the database. `years`: only these of the searchable list (default: all it offers). The plain pages of
    2020 to 2023 no longer change, so a year is read only while the database has nothing from it."""
    say = progress or (lambda _m: None)
    with _sync_locks["rera"]:
        SYNC["rera"].update(running=True, error="", message="Starting")

        def p(m: str) -> None:
            SYNC["rera"]["message"] = m
            say(m)

        try:
            rows = tnrera.scrape_rera(p, headless=_headless(), years=years)
            with session_scope() as db:
                n = tnrera.upsert_rera(db, rows)
                missing = _old_years_missing(db)
                wrong = tnrera.wrong_locations(db) if missing else set()
                known = [(r.village, r.taluk, r.district, r.lat, r.lon) for r in db.query(ReraProject).filter(
                    ReraProject.lat.isnot(None), ReraProject.lon.isnot(None)).all() if r.reg_no not in wrong] if missing else []
            if missing:
                old = tnrera.fetch_old_years(missing, known, p)
                with session_scope() as db:
                    n += tnrera.upsert_rera(db, old)
            stamp = now().isoformat(timespec="seconds")
            with session_scope() as db:
                db.merge(AppSetting(key=_RERA_READ, value=stamp))
                total = db.query(func.count(ReraProject.reg_no)).scalar() or 0
                others.settle(db)  # a layout CMDA approved earlier may be registered now
            SYNC["rera"].update(updated=datetime.now().isoformat(timespec="seconds"), message=f"{total} layouts cached")
            return n
        except Exception as e:  # noqa: BLE001
            SYNC["rera"]["error"] = str(e)[:300]
            raise
        finally:
            SYNC["rera"]["running"] = False


_rera_tried = 0.0


def keep_rera_current(start: Callable[[str, Callable], bool] | None = None, clock: Callable[[], float] = time.time) -> bool:
    """Called by the background loop: reads new registrations by itself once a day (Settings), and the older years while they are missing.
    A failed try is repeated after an hour. Returns True when a read was started."""
    global _rera_tried
    with session_scope() as db:
        hours = float(effective(db)["nearby.sync_hours"])
        have = db.query(func.count(ReraProject.reg_no)).scalar() or 0
        missing = _old_years_missing(db)
        row = db.get(AppSetting, _RERA_READ)
        last = datetime.fromisoformat(row.value) if row and row.value else None
    if hours <= 0 or not have or SYNC["rera"]["running"] or clock() - _rera_tried < 3600:
        return False  # an empty list is filled by the first analysis or the Sync button
    if last is not None and not missing and (now() - last).total_seconds() < hours * 3600:
        return False
    _rera_tried = clock()
    today = date.today()
    years = None if last is None else [str(today.year)] + ([str(today.year - 1)] if today.month == 1 else [])

    def job(_ev) -> None:
        from . import lead_log
        try:
            before = data_counts()["rera"]
            sync_rera(years=years)
            total = data_counts()["rera"]
            lead_log.log("system", f"TNRERA list read: {total - before} new layouts, {total} in all", "ok")
        except Exception as e:  # noqa: BLE001 - the list we have keeps working
            lead_log.log("system", f"TNRERA list could not be read, trying again in an hour: {lead_log.safe(e)}", "warn")

    return (start or jobs.start)("sync:rera", job)


def sync_cmda(cancel: threading.Event | None = None) -> int:
    """Read CMDA's approved layouts (others.py). The plans already read are kept, so a stopped read goes on where it was."""
    with _sync_locks["cmda"]:
        SYNC["cmda"].update(running=True, error="", message="Starting")
        try:
            n = others.sync_cmda(lambda m: SYNC["cmda"].update(message=m), stop=cancel.is_set if cancel else lambda: False)
            SYNC["cmda"].update(updated=datetime.now().isoformat(timespec="seconds"), message=f"{n} new layouts read")
            return n
        except Exception as e:  # noqa: BLE001
            SYNC["cmda"]["error"] = str(e)[:300]
            raise
        finally:
            SYNC["cmda"]["running"] = False


_cmda_tried = 0.0


def keep_cmda_current(start: Callable[[str, Callable], bool] | None = None, clock: Callable[[], float] = time.time) -> bool:
    """Called by the background loop: reads CMDA's list as often as TNRERA's, and the plans that are still waiting. True when a read was started."""
    global _cmda_tried
    with session_scope() as db:
        s = effective(db)
        hours = float(s["nearby.sync_hours"]) if int(s["nearby.max_other"]) > 0 else 0
        last, left = others.list_read_at(db), others.waiting(db)
        ready = bool(db.query(ReraProject.reg_no).first())  # it is compared with TNRERA's list, so that one comes first
    if hours <= 0 or not ready or SYNC["cmda"]["running"] or clock() - _cmda_tried < 3600:
        return False
    if last is not None and not left and (now() - last).total_seconds() < hours * 3600:
        return False
    _cmda_tried = clock()

    def job(ev: threading.Event) -> None:
        from . import lead_log
        try:
            n = sync_cmda(ev)
            if n:
                lead_log.log("system", f"CMDA's approved layouts read: {n} new, {data_counts()['other']} of all are not on TNRERA's list", "ok")
        except Exception as e:  # noqa: BLE001 - what was read already keeps working
            lead_log.log("system", f"CMDA's layouts could not be read, trying again in an hour: {lead_log.safe(e)}", "warn")

    return (start or jobs.start)("sync:cmda", job)


def sync_geo(progress: Callable[[str], None] | None = None) -> int:
    say = progress or (lambda _m: None)
    with _sync_locks["geo"]:
        SYNC["geo"].update(running=True, error="", message="Starting")

        def p(m: str) -> None:
            SYNC["geo"]["message"] = m
            say(m)

        try:
            rows = geo.crawl_geo(p, headless=_headless())
            with session_scope() as db:
                n = geo.replace_geo(db, rows)
            SYNC["geo"].update(updated=datetime.now().isoformat(timespec="seconds"), message=f"{n} villages cached")
            return n
        except Exception as e:  # noqa: BLE001
            SYNC["geo"]["error"] = str(e)[:300]
            raise
        finally:
            SYNC["geo"]["running"] = False


def data_counts() -> dict[str, int]:
    with session_scope() as db:
        return {
            "rera": db.query(func.count(ReraProject.reg_no)).scalar() or 0,
            "geo": db.query(func.count(GeoVillage.id)).scalar() or 0,
            **others.counts(db),
        }


# ====================================================================== helpers
def _check(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise Cancelled()


def _apply(layout: Layout, fields: dict[str, Any], source: str, url: str | None = None, confidence: float | None = None,
           overwrite: tuple[str, ...] = (), overwrite_from: tuple[str, ...] = ()) -> list[str]:
    """Fill only empty fields, never touch anything the user typed. Returns the fields that were set.

    `overwrite` lists fields that may replace a weaker, non-user value whose source is in `overwrite_from`
    (e.g. a web-found launch date replaces the TNRERA registration-date proxy)."""
    prov = dict(layout.provenance or {})
    changed: list[str] = []
    for k, v in fields.items():
        if v in (None, "", []) or not hasattr(layout, k):
            continue
        if (prov.get(k) or {}).get("source") == "user":
            continue
        cur = getattr(layout, k)
        weaker = k in overwrite and (prov.get(k) or {}).get("source") in overwrite_from
        if cur in (None, "", [], "-") or weaker:
            setattr(layout, k, v)
            prov[k] = {"source": source, "confidence": confidence, "url": url}
            changed.append(k)
    layout.provenance = prov
    return changed


def _to_date(v: Any) -> date | None:
    if isinstance(v, date):
        return v
    if not v:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m", "%d-%m-%Y", "%d/%m/%Y", "%b-%y", "%b %Y", "%Y"):
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            continue
    return None


def _num(v: Any, as_int: bool = False) -> float | int | None:
    try:
        f = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return int(f) if as_int else f


def _gemini_fields(d: dict[str, Any]) -> dict[str, Any]:
    surveys = d.get("survey_numbers")
    if isinstance(surveys, str):
        surveys = [x.strip() for x in surveys.split(",") if x.strip()]
    return {
        "developer": d.get("developer"), "project_name": d.get("project_name"),
        "city": d.get("city"), "region": d.get("region"), "micro_market": d.get("micro_market"),
        "village": d.get("village"), "taluk": d.get("taluk"), "district": d.get("district"),
        "survey_numbers": [str(x) for x in surveys] if isinstance(surveys, list) else None,
        "launched_units": _num(d.get("launched_units"), True), "launched_sqft": _num(d.get("launched_sqft")),
        "unit_size_range": d.get("unit_size_range"), "launch_bsp": _num(d.get("launch_bsp")),
        "current_bsp": str(d["current_bsp"]) if d.get("current_bsp") not in (None, "") else None,
        "launch_date": _to_date(d.get("launch_date")), "completion_date": _to_date(d.get("completion_date")),
        "current_status": d.get("current_status"), "rera_no": d.get("rera_no"),
        "lat": _num(d.get("lat")), "lon": _num(d.get("lon")),
    }


def _date_str(d: date) -> str:
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"


# ====================================================================== PREPARE
def prepare(analysis_id: str, cancel: threading.Event) -> None:
    try:
        with session_scope() as db:
            a = db.get(Analysis, analysis_id)
            s = effective(db, a.overrides)
            layout_ids = [l.id for l in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).order_by(Layout.sort).all()]
        set_progress(analysis_id, "layouts", 0.0, status="preparing", error="")
        emit(analysis_id, "layouts", f"Preparing {len(layout_ids)} layouts")
        layout_ids += other_layouts(analysis_id, s, cancel)
        missed = _stage_layouts(analysis_id, layout_ids, s, cancel)
        _check(cancel)
        area_research(analysis_id, s, missed=missed)
        _stage_surveys(analysis_id, layout_ids, s, cancel)
        _stage_plan(analysis_id, layout_ids, s, cancel)
        set_progress(analysis_id, "plan", 1.0, status="plan_ready")
        emit(analysis_id, "plan", "Search plan is ready — review it, then press Run", level="ok")
    except Cancelled:
        if jobs.stopping:
            return
        set_progress(analysis_id, status="cancelled")
        emit(analysis_id, "", "Cancelled", level="warn")
    except Exception as e:  # noqa: BLE001
        why = plain.run(e)
        set_progress(analysis_id, status="failed", error=why)
        emit(analysis_id, "", f"The preparation stopped. {why}", level="error")


def other_layouts(analysis_id: str, s: dict[str, Any], cancel: threading.Event, named_only: bool = False) -> list[str]:
    """A lead's analysis also gets the nearest layouts that are not on TNRERA's list (others.py): the villages around the land are searched
    on the websites first, unless that was done lately. `named_only`: only those a website can give a price for. It never fails the run.
    Returns the ids of the layouts that were added."""
    most = int(s["nearby.max_other"])
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        lat, lon = a.subject_lat, a.subject_lon
        if most <= 0 or lat is None or lon is None or not db.query(Lead.id).filter_by(analysis_id=analysis_id).first():
            return []
        villages = others.villages_near(db, lat, lon, s)
    provider = websearch.chain(s) if s["sources.web_search"] and s["sources.gemini"] and env().has_gemini else ""
    lists: list[others.Places] = []  # TNRERA's list is arranged once, and only when a village really has to be searched
    one_at_a_time = threading.Lock()
    failed: list[str] = []

    def places() -> others.Places:
        with one_at_a_time:
            if not lists:
                with session_scope() as db:
                    lists.append(others.Places(db))
            return lists[0]

    def search(v: dict[str, Any]) -> None:
        if failed or cancel.is_set():
            return  # the next village would fail the same way
        try:
            r = others.search_village(v, provider, str(s["gemini.model"]), float(s["nearby.other_days"]), places)
        except Exception as e:  # noqa: BLE001
            failed.append(plain.web(e))
            return
        if r is not None:
            emit(analysis_id, "layouts", f"{v['village']}: the websites name {r['found']} layouts, {r['new']} of them are not in TNRERA", level="ok" if r["new"] else "info")

    if provider and villages:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(search, villages))
        _check(cancel)
    if failed:
        emit(analysis_id, "layouts", f"The websites could not be searched for more layouts: {failed[0]}", level="warn")
    with session_scope() as db:
        rows = others.nearby(db, lat, lon, float(s["layouts.default_radius_km"]), s)
        lays = db.query(Layout).filter_by(analysis_id=analysis_id).all()
        have = {l.other_key for l in lays if l.other_key}
        free = most - len(have)
        picks = others.pick([x for x in rows if x[1].key not in have and (x[1].name or not named_only)], free) if free > 0 else []
        new = [others.new_layout(analysis_id, km, o) for km, o in picks]
        db.add_all(new)
        others.order_by_distance([*lays, *new])
        db.flush()
        ids, names = [l.id for l in new], ", ".join(l.project_name for l in new)
    if ids:
        emit(analysis_id, "layouts", f"Added {len(ids)} layouts that are not in TNRERA: {names}", level="ok")
    return ids


def prepare_then_run(analysis_id: str, cancel: threading.Event) -> None:
    """A lead's analysis: the searches follow the preparation by themselves (a person types the CAPTCHAs)."""
    prepare(analysis_id, cancel)
    if cancel.is_set():
        return
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        ready = a is not None and a.status == "plan_ready"
    if ready:
        run_analysis(analysis_id, cancel)


def _wait_sync(kind: str, cancel: threading.Event) -> None:
    import time

    while SYNC[kind]["running"]:
        _check(cancel)
        time.sleep(1)



SQM_TO_SQFT = 10.7639
# extracted key -> Layout column. Order matters: the first value that fills an empty column wins.
_WEB_FIELDS = [
    ("total_plots", "launched_units"), ("launch_date", "launch_date"), ("completion_date", "completion_date"),
    ("survey_numbers", "survey_numbers"), ("launch_price_per_sqft", "launch_bsp"), ("current_price_per_sqft", "current_bsp"),
    ("unit_size_range", "unit_size_range"), ("plottable_area_sqm", "launched_sqft"), ("launched_sqft", "launched_sqft"),
    ("total_extent_sqm", "launched_sqft"), ("developer", "developer"), ("status", "current_status"), ("village", "village"),
]


def _clean_web_value(key: str, col: str, v: Any) -> Any:
    """Convert and sanity-check one extracted value; None = reject."""
    if col in ("launch_date", "completion_date"):
        d = _to_date(v)
        return d if d and date(1990, 1, 1) <= d <= date.today().replace(year=date.today().year + 3) else None
    if col == "launched_units":
        n = _num(v, True)
        return n if n and 1 <= n <= 20000 else None
    if col == "launch_bsp":
        n = _num(v)
        return float(n) if n and 100 <= n <= 300000 else None
    if col == "launched_sqft":
        n = _num(v)
        if not n:
            return None
        n = n * SQM_TO_SQFT if key.endswith("_sqm") else n
        return round(float(n)) if 500 <= n <= 5e7 else None
    if col == "unit_size_range":  # '600 sq.ft - 3,600 Sq. Ft' -> '600 - 3600', the way the Excel writes it
        n = [int(float(x.replace(",", ""))) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", str(v))]
        n = [x for x in n if 200 <= x <= 50000]
        return (str(n[0]) if min(n) == max(n) else f"{min(n)} - {max(n)}") if n else None
    if col == "survey_numbers":
        items = v if isinstance(v, list) else re.split(r"[,;]", str(v))
        out = [re.sub(r"\s+", "", str(x)) for x in items if re.search(r"\d", str(x))]
        return out[:60] or None
    return str(v).strip()[:80] or None


def web_research(analysis_id: str, lay: Layout, subject: str, s: dict[str, Any], announce: Callable[[str], None], fresh: float = 0.0,
                 missed: list[str] | None = None) -> int:
    """Search real-estate sites for this layout and fill plots / launch date / survey numbers / prices with source links.
    When its prices could not be read, the reason is added to `missed`."""
    missed = missed if missed is not None else []
    if not s["sources.web_search"]:
        return 0
    provider = websearch.chain(s)
    if not provider:
        announce("Web search is off: add JINA_API_KEY to .env, or install our own search (python search/install.py), so real-estate sites can be read")
        return 0
    name = lay.project_name
    t0 = time.time()
    try:
        hits = websearch.research(name, lay.village, lay.district, lay.developer, provider=provider,
                                  domains=websearch.split_domains(str(s["web.domains"])), n=int(s["web.max_results"]),
                                  read_pages=int(s["web.read_pages"]), rera_no=lay.rera_no, taluk=lay.taluk, fresh=bool(fresh))
    except websearch.SearchError as e:
        missed.append(plain.web(e))
        emit(analysis_id, "layouts", f"{name}: websites could not be searched: {plain.web(e)}", level="warn")
        return 0
    if not (env().has_gemini and s["sources.gemini"]):
        emit(analysis_id, "layouts", f"{name}: found {len(hits)} pages but Gemini is off, cannot read them", level="warn")
        return 0
    prices: dict[str, Any] = {}
    try:
        prices = area_prices.development_prices(name, lay.village, lay.taluk, lay.developer, provider, str(s["gemini.model"]), int(s["web.read_pages"]), fresh)
    except Exception as e:  # noqa: BLE001 - the other facts are still worth having
        missed.append(plain.web(e))
        emit(analysis_id, "layouts", f"{name}: website prices could not be read: {plain.web(e)}", level="warn")
    if not hits and not any(prices.get(k) for k in ("asking", "launch")):
        emit(analysis_id, "layouts", f"{name}: no real-estate pages found for it", level="info")
        return 0
    try:
        facts = gemini.extract_layout_facts(name, {"village": lay.village, "district": lay.district, "developer": lay.developer, "near": subject},
                                            hits, s["gemini.model"])
    except Exception as e:  # noqa: BLE001
        emit(analysis_id, "layouts", f"{name}: details on the websites could not be read: {plain.web(e)}", level="warn")
        facts = {}
    set_: list[str] = []
    # Prices: every advert of this development, worked out in code. Never from its ECs (deeds show the guideline value).
    for kind, col, key in (("asking", "current_bsp", "current_price_per_sqft"), ("launch", "launch_bsp", "launch_price_per_sqft")):
        found = prices.get(kind)
        if found:
            facts[key] = {"value": found["text"] if kind == "asking" else found["mid"], "url": found["url"]}
    prov_before = dict(lay.provenance or {})
    preferred = websearch.split_domains(str(s["web.domains"]))
    for key, col in _WEB_FIELDS:
        f = facts.get(key)
        if not f:
            continue
        val = _clean_web_value(key, col, f["value"])
        if val is None:
            continue
        if col == "launched_units" and lay.launched_units and lay.launched_units != val and (prov_before.get(col) or {}).get("source") == "rera":
            lay.notes = (lay.notes + "\n" if lay.notes else "") + f"Listing sites say {val} plots ({f['url']}); TNRERA says {lay.launched_units}"
            continue
        conf = 0.8 if "verified.realestate" in f["url"] else 0.75 if any(d in f["url"] for d in preferred) else 0.6
        set_ += _apply(lay, {col: val}, "web", f["url"], conf, overwrite=("launch_date", "current_bsp", "launch_bsp", "unit_size_range"),
                       overwrite_from=("rera", "derived", "gemini") + (("web",) if fresh else ()))
    if facts.get("_conflicts"):
        lay.notes = (lay.notes + "\n" if lay.notes else "") + f"Sources disagree: {facts['_conflicts']}"
    if set_:
        urls = list(dict.fromkeys(h.url for h in hits))[:4]
        lay.notes = (lay.notes + "\n" if lay.notes else "") + "Web sources: " + "; ".join(urls)
    where = ", ".join(f"{c} ← {urlparse((lay.provenance.get(c) or {}).get('url') or '').netloc.removeprefix('www.')}" for c in dict.fromkeys(set_))
    emit(analysis_id, "layouts", f"{name}: web research ({len(hits) + int(prices.get('pages') or 0)} pages, {time.time() - t0:.0f}s) set {len(set_)} fields" + (f": {where}" if where else ""),
         level="ok" if set_ else "info")
    return len(set_)


AREA_FRESH_DAYS = 7


def refresh_websites(analysis_id: str, cancel: threading.Event) -> None:
    """Read the websites again for every layout and the area, without touching the ECs: no CAPTCHA. Works on a finished analysis."""
    try:
        with session_scope() as db:
            a = db.get(Analysis, analysis_id)
            s, subject = effective(db, a.overrides), a.subject_name
        other_layouts(analysis_id, s, cancel, named_only=True)
        with session_scope() as db:
            ids = [l.id for l in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).order_by(Layout.sort).all() if l.role != "subject"]
        emit(analysis_id, "layouts", f"Reading the websites again for {len(ids)} layouts")
        said: set[str] = set()
        missed: list[str] = []
        started = time.time()  # phases of one development share one lookup within this refresh

        def announce(m: str) -> None:
            if m not in said:
                said.add(m)
                emit(analysis_id, "layouts", m, level="warn")

        def one(lid: str) -> None:
            if cancel.is_set():
                return
            with session_scope() as db:
                web_research(analysis_id, db.get(Layout, lid), subject, s, announce, fresh=started, missed=missed)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(one, ids))
        if cancel.is_set():
            return
        area_research(analysis_id, s, fresh=True, missed=missed)
        with session_scope() as db:
            for lay in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).all():
                recompute_layout(db, lay, s)
            for lead in db.query(Lead).filter_by(analysis_id=analysis_id).all():
                if lead.class_by != "manual":
                    lead.classified_at = None  # the class is worked out again with the new prices
        if not missed:
            emit(analysis_id, "layouts", "Website prices and details are up to date", level="ok")
    except Exception as e:  # noqa: BLE001
        emit(analysis_id, "layouts", f"Reading the websites stopped: {plain.run(e)}", level="error")


def area_research(analysis_id: str, s: dict[str, Any], fresh: bool = False, missed: list[str] | None = None) -> None:
    """What websites ask for plots around the subject land (kept on the analysis). It never fails the run, but a search that failed is
    kept too ("error"), so the lead says that its price could not be checked. `missed`: failures of the layouts' own searches."""
    if not (s["sources.web_search"] and s["sources.area_prices"]):
        return

    def failed(why: str, message: str) -> None:
        with session_scope() as db:
            a = db.get(Analysis, analysis_id)
            a.area_price = {**(a.area_price or {}), "error": why}  # prices read earlier are kept
        emit(analysis_id, "layouts", message, level="warn")

    provider = websearch.chain(s)
    if not provider:
        return failed("no search key is set on the server (JINA_API_KEY)", "No website prices: add JINA_API_KEY to .env")
    if not (env().has_gemini and s["sources.gemini"]):
        return failed("Gemini is off, and it is needed to read the pages", "No website prices: Gemini is needed to read the pages")
    need = int(s["leads.web_min_listings"])
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        have = a.area_price or {}
        lays = [l for l in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).all() if l.role != "subject"]
        places = area_prices.places_near(lays)
        own = lead_class.web_price(lays, None)["n"]
        around: list[Any] = [l for l in lays if l.distance_km is not None and l.distance_km <= area_prices.WIDER_KM]
        if a.subject_lat is not None and a.subject_lon is not None:
            around += [SimpleNamespace(village=p.village, taluk=p.taluk, district=p.district, distance_km=d)
                       for d, p in tnrera.pick(db, a.subject_lat, a.subject_lon, area_prices.WIDER_KM, s)[0]]
        further = area_prices.places_near(around, skip=places)
    enough = (have.get("n") or 0) + own >= need or have.get("wider")
    if not fresh and not missed and not have.get("error") and have.get("n") and enough and have.get("at") and (now() - datetime.fromisoformat(have["at"])).days < AREA_FRESH_DAYS:
        emit(analysis_id, "layouts", f"Website prices: reusing the {have['n']} listings read on {have['at'][:10]}")
        return
    if not places:
        places, further = further, []
    if not places:
        return
    model = str(s["gemini.model"])
    try:
        r = area_prices.research(places, provider, model)
    except Exception as e:  # noqa: BLE001
        why = plain.web(e)
        return failed(why, f"Website prices could not be checked: {why}")
    if r["n"] + own < need and further:
        names = ", ".join(p["village"] for p in further)
        emit(analysis_id, "layouts", f"Only {r['n']} plot adverts in the nearest villages: looking further, in {names}")
        try:
            r = area_prices.widen(r, area_prices.research(further, provider, model), further)
        except Exception as e:  # noqa: BLE001 - what the nearest villages gave is kept
            r = {**r, "error": plain.web(e)}
    if missed and not r.get("error"):
        r = {**r, "error": missed[0]}
    if r.get("error"):
        emit(analysis_id, "layouts", f"Some website prices could not be checked: {r['error']}", level="warn")
    dropped = []
    with session_scope() as db:
        db.get(Analysis, analysis_id).area_price = {**r, "at": now().isoformat()}
        if r["n"] >= int(s["leads.web_min_listings"]):  # a page about another project of the same name shows itself by its price
            for lay in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).all():
                prov = dict(lay.provenance or {})
                for field in ("current_bsp", "launch_bsp"):
                    if (prov.get(field) or {}).get("source") != "web":
                        continue
                    v = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(getattr(lay, field) or "").replace(",", ""))]
                    if v and not r["median"] / 3 <= sum(v) / len(v) <= r["median"] * 3:
                        dropped.append(f"{lay.project_name}: ignored a website price of Rs {getattr(lay, field)} per sqft, far from the Rs {r['median']:,} usual here")
                        setattr(lay, field, "" if field == "current_bsp" else None)
                        prov.pop(field)
                lay.provenance = prov
    for d in dropped:
        emit(analysis_id, "layouts", d, level="warn")
    if r["n"]:
        emit(analysis_id, "layouts", f"Website prices around {', '.join(r['places'])}: {r['n']} plots for sale, middle price Rs {r['median']:,} per sqft "
                                     f"(Rs {r['low']:,} to {r['high']:,}) from {', '.join(r['sites'][:4])}", level="ok")
    else:
        emit(analysis_id, "layouts", f"No plot adverts with a price found around {', '.join(r['places'])}", level="info")


def _stage_layouts(analysis_id: str, layout_ids: list[str], s: dict[str, Any], cancel: threading.Event) -> list[str]:
    """Returns why website prices of a layout could not be read, one line per failure."""
    missed: list[str] = []
    use_rera = bool(s["sources.rera"])
    use_gemini = bool(s["sources.gemini"]) and env().has_gemini
    base = 0.0  # share of this stage's bar spent on the one-time TNRERA download
    if use_rera and data_counts()["rera"] == 0:
        emit(analysis_id, "layouts", "TNRERA list not cached yet — downloading it once (about a minute)", level="info")
        if SYNC["rera"]["running"]:
            _wait_sync("rera", cancel)
        else:
            base = 0.4
            seen = {"n": 0}

            def on_msg(m: str) -> None:
                seen["n"] += 1
                emit(analysis_id, "layouts", f"TNRERA: {m}")
                set_progress(analysis_id, "layouts", min(base - 0.02, 0.05 * seen["n"]))

            try:
                n = sync_rera(on_msg)
                emit(analysis_id, "layouts", f"TNRERA cached: {n} registered layouts", level="ok")
            except Exception as e:  # noqa: BLE001
                emit(analysis_id, "layouts", f"TNRERA download failed: {str(e)[:160]}", level="warn")
    if not env().has_gemini and s["sources.gemini"]:
        emit(analysis_id, "layouts", "No GEMINI_API_KEY found — skipping Gemini lookups", level="warn")

    done = 0
    said: set[str] = set()

    def announce_once(msg: str) -> None:
        if msg not in said:
            said.add(msg)
            emit(analysis_id, "layouts", msg, level="warn")

    def one(lid: str) -> None:
        _check(cancel)
        with session_scope() as db:
            lay = db.get(Layout, lid)
            a = db.get(Analysis, analysis_id)
            name = lay.project_name or "(unnamed)"
            matched = ""
            if lay.other_key:  # it is not on TNRERA's list, that was checked before it was added
                pass
            elif use_rera and data_counts()["rera"]:
                hits = tnrera.find_by_name(db, lay.project_name, hint_village=lay.village)
                if lay.rera_no:
                    exact = db.get(ReraProject, lay.rera_no)
                    hits = [(1.0, exact)] + hits if exact else hits
                if hits and not lay.rera_no and lay.lat is not None and lay.lon is not None:
                    hits = tnrera.rank_by_proximity(hits, lay.lat, lay.lon)  # same name twice: take the one at the coordinates given
                if hits and hits[0][0] >= 0.72:
                    score, p = hits[0]
                    ch = _apply(lay, tnrera.rera_to_layout_fields(p), "rera", "https://rera.tn.gov.in/registered-layout/tn", round(score, 2))
                    matched = f"TNRERA {p.reg_no} ({score:.2f})"
                    alike = [f"{h.project_name} [{h.village}] ({sc:.2f})" for sc, h in hits[1:4] if sc >= score - 0.1]
                    if alike:
                        lay.notes = (lay.notes + "\n" if lay.notes else "") + "Other TNRERA matches: " + "; ".join(alike)
                    if lay.source == "manual":
                        lay.source = "rera"
                    emit(analysis_id, "layouts", f"{name}: matched {matched}, filled {len(ch)} fields", level="ok")
                else:
                    emit(analysis_id, "layouts", f"{name}: no confident TNRERA match", level="info")
            # your own land is not a marketed layout, and one that only has CMDA's number cannot be looked up: nothing to search on the web
            is_subject = lay.role == "subject" or others.nameless(lay)
            if not is_subject:
                web_research(analysis_id, lay, a.subject_name, s, announce_once, missed=missed)
            missing = [k for k in ("developer", "survey_numbers", "village", "launched_units", "launch_date", "city", "micro_market") if not getattr(lay, k)]
            if use_gemini and missing and not is_subject:
                try:
                    hints = {"village": lay.village, "taluk": lay.taluk, "district": lay.district, "developer": lay.developer,
                             "rera_no": lay.rera_no, "near": a.subject_name}
                    data = gemini.lookup_layout(lay.project_name, hints, s["gemini.model"], bool(s["sources.gemini_search"]))
                    srcs = data.get("_sources") or []
                    conf = min(0.8, float(data.get("confidence") or 0.5))
                    fields = _gemini_fields(data)
                    if not data.get("_grounded", True):
                        # no web evidence: keep only low-risk place labels and mark them as weak
                        fields = {k: v for k, v in fields.items() if k in ("city", "micro_market", "village", "taluk", "district")}
                        conf = min(conf, 0.35)
                        if data.get("_search_wanted"):  # asked to search but it is out of quota; if the switch is off there is nothing to warn about
                            announce_once("Gemini's own Google Search is out of quota on this key, so city / micro-market come from the model's knowledge "
                                          "(low confidence, editable). Plots, dates and surveys come from the pages read by web search.")
                    ch = _apply(lay, fields, "gemini", srcs[0]["url"] if srcs else None, conf)
                    if srcs:
                        lay.notes = (lay.notes + "\n" if lay.notes else "") + "Gemini sources: " + "; ".join(x["url"] for x in srcs[:4])
                    emit(analysis_id, "layouts", f"{name}: Gemini filled {len(ch)} fields", level="ok" if ch else "info")
                except Exception as e:  # noqa: BLE001
                    emit(analysis_id, "layouts", f"{name}: no help from Gemini: {plain.gemini(e)}", level="warn")
            if a.subject_lat is not None and a.subject_lon is not None and lay.lat is not None and lay.lon is not None and not lay.other_key:
                lay.distance_km = round(tnrera.haversine_km(a.subject_lat, a.subject_lon, lay.lat, lay.lon), 2)
            lay.status = "enriched"

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(one, lid) for lid in layout_ids]
        for f in as_completed(futs):
            f.result()
            done += 1
            set_progress(analysis_id, "layouts", base + (1 - base) * done / max(1, len(layout_ids)))
    set_progress(analysis_id, "layouts", 1.0)
    return missed


def _stage_surveys(analysis_id: str, layout_ids: list[str], s: dict[str, Any], cancel: threading.Event) -> None:
    set_progress(analysis_id, "surveys", 0.0)
    tn_note_sent = False
    for i, lid in enumerate(layout_ids, 1):
        _check(cancel)
        with session_scope() as db:
            lay = db.get(Layout, lid)
            if not lay.survey_numbers and s["sources.tngis"]:
                res = tngis.lookup_surveys(lay.village, lay.taluk, lay.district, lay.lat, lay.lon)
                if res.surveys:
                    _apply(lay, {"survey_numbers": res.surveys}, "tngis", "https://tngis.tn.gov.in/apps/gi_viewer/", 0.9)
                elif not tn_note_sent:
                    emit(analysis_id, "surveys", f"TNGIS: {res.note}", level="info")
                    tn_note_sent = True
            if not lay.survey_numbers and lay.other_key:
                emit(analysis_id, "surveys", f"{lay.project_name}: no website gives its survey number, so it counts for the price only", level="info")
            elif lay.survey_numbers:
                emit(analysis_id, "surveys", f"{lay.project_name}: {len(lay.survey_numbers)} survey numbers ({', '.join(lay.survey_numbers[:4])}…)", level="ok")
            else:
                emit(analysis_id, "surveys", f"{lay.project_name}: no survey numbers found — add them in the plan", level="warn")
        set_progress(analysis_id, "surveys", i / max(1, len(layout_ids)))


def _stage_plan(analysis_id: str, layout_ids: list[str], s: dict[str, Any], cancel: threading.Event) -> None:
    set_progress(analysis_id, "plan", 0.0)
    base = 0.0
    if data_counts()["geo"] == 0:
        emit(analysis_id, "plan", "Registration geography not cached yet — loading it once (a minute or two)")
        if SYNC["geo"]["running"]:
            _wait_sync("geo", cancel)
        else:
            base = 0.6
            seen = {"n": 0}

            def on_msg(m: str) -> None:
                seen["n"] += 1
                if seen["n"] % 4 == 1:  # the crawl reports every district; keep the log readable
                    emit(analysis_id, "plan", f"Geography: {m}")
                set_progress(analysis_id, "plan", min(base - 0.02, 0.02 * seen["n"]))

            try:
                n = sync_geo(on_msg)
                emit(analysis_id, "plan", f"Geography cached: {n} villages", level="ok")
            except Exception as e:  # noqa: BLE001
                emit(analysis_id, "plan", f"Geography load failed: {str(e)[:160]}", level="warn")
    use_gemini = bool(s["sources.gemini"]) and env().has_gemini

    for i, lid in enumerate(layout_ids, 1):
        _check(cancel)
        notes: list[tuple[str, str]] = []  # written to the log after the layout is saved
        with session_scope() as db:
            lay = db.get(Layout, lid)
            if (lay.provenance or {}).get("plan", {}).get("source") == "user" and lay.plan:
                emit(analysis_id, "plan", f"{lay.project_name}: keeping your edited plan")
                continue
            if tnrera.city_numbers(db, lay):
                notes.append((f"{lay.project_name}: city layout, searched by its town survey number ({', '.join(tnrera.search_surveys(lay.survey_numbers)[:6])})", "info"))
            bases = tnrera.search_surveys(list(lay.survey_numbers or []))
            cands = geo.resolve_village(db, lay.village, lay.taluk, lay.district) if lay.village else []
            entry: dict[str, Any] = {"zone": "", "district": "", "sro": "", "villages": [], "confidence": 0.0, "note": "", "alternatives": []}
            if cands:
                top = cands[0]
                close = [c for c in cands if c["score"] >= top["score"] - 0.04]
                if len(close) > 1 and use_gemini:
                    try:
                        opts = [f"{c['village']} (SRO {c['sro']}, {c['district']}, zone {c['zone']})" for c in close]
                        idx = gemini.pick_candidate(
                            f"Layout '{lay.project_name}' lies in village '{lay.village}', taluk '{lay.taluk}', district '{lay.district}', Tamil Nadu. "
                            "Which registration village/SRO should be searched for its Encumbrance Certificate?", opts, s["gemini.model"])
                        if idx is not None:
                            top = close[idx]
                    except Exception:  # noqa: BLE001
                        pass
                entry.update(zone=top["zone"], district=top["district"], sro=top["sro"], confidence=top["confidence"],
                             villages=[{"village": top["village"], "surveys": bases}],
                             alternatives=[c for c in cands if c is not top][:4])
                if len(close) > 1:
                    entry["note"] = "Several similar villages — check the choice"
            else:
                entry["villages"] = [{"village": lay.village, "surveys": bases}]
                entry["note"] = "Village not found in the portal list — choose SRO and village"
            if not bases:
                entry["note"] = (entry["note"] + "; " if entry["note"] else "") + "No survey numbers yet"
            lay.plan = [entry]
            lay.status = "planned"
            if lay.other_key and not bases:
                continue  # it counts for the price only: no EC to plan (a survey number can still be typed in)
            notes.append((f"{lay.project_name}: {entry['sro'] or '?'} / {entry['villages'][0]['village'] or '?'} · {len(bases)} survey numbers",
                          "ok" if entry["sro"] and bases else "warn"))
            notes += [(f"{lay.project_name}: {x['text']}", "warn") for x in plan_check.problems(db, lay)]
        for text, level in notes:
            emit(analysis_id, "plan", text, level=level)
        set_progress(analysis_id, "plan", base + (1 - base) * i / max(1, len(layout_ids)))


# ====================================================================== RUN
def _signature(zone: str, district: str, sro: str, items: list[dict], start: str, end: str, vtype: str) -> str:
    return hashlib.sha1(json.dumps([zone, district, sro, items, start, end, vtype], sort_keys=True).encode()).hexdigest()[:20]


TOO_MANY = re.compile(r"more than\s*200|அதிகபட்ச\s+எண்ணிக்கை", re.I)
MIN_PART_DAYS = 45  # a part shorter than this is not split again


def _task_age_days(t: ECTask) -> float | None:
    """How long ago a finished search was made. None = unknown (rows from before this was recorded and without a file)."""
    if t.searched_at:
        return (now() - t.searched_at).total_seconds() / 86400
    try:
        return (time.time() - Path(t.pdf_path).stat().st_mtime) / 86400 if t.pdf_path else None
    except OSError:
        return None


def _find_previous(tasks: list[ECTask], lay: Layout, entry: dict, items: list[dict], sig: str, vtype: str, d_start: date, reuse_days: int) -> ECTask | None:
    """An earlier search that already answers this one: the same request, or the same place asked within the last `reuse_days`
    covering at least these survey numbers. The end date moves every day, so comparing whole requests would repeat every CAPTCHA."""
    mine = [t for t in tasks if t.layout_id == lay.id and not t.parent_id and not t.signature.startswith("upload-")]
    exact = next((t for t in mine if t.signature == sig), None)
    if exact is not None:
        return exact
    want = {(i["village"], i["survey"], i.get("sub", "")) for i in items}
    for t in mine:
        if (t.zone, t.district, t.sro) != (entry["zone"], entry["district"], entry["sro"]) or (t.vtype and t.vtype != vtype):
            continue
        if not want <= {(i.get("village"), i.get("survey"), i.get("sub", "")) for i in t.items or []}:
            continue
        asked = D.parse(t.req_start)
        if asked and d_start < asked - timedelta(days=31):
            continue  # now a clearly longer history is wanted
        if t.status in ("done", "empty"):
            age = _task_age_days(t)
            if reuse_days <= 0 or (age is not None and age > reuse_days):
                continue
            return t
        if t.status == "split" or TOO_MANY.search(t.message or ""):
            return t
    return None


def _drop_task(db, t: ECTask) -> None:
    db.query(ECEntry).filter_by(task_id=t.id).delete()  # its rows go with it, or a re-run would count the same sales twice
    db.delete(t)


HISTORY = "older land history"


def split_task(db, t: ECTask, launch: date | None, max_parts: int, history: bool = True) -> tuple[list[str], str]:
    """Replace a search the portal finds too big by two shorter periods. Returns (new task ids, why not).

    The first cut is half a year before the launch, so one part holds the sales that matter and the other only the land's older
    history; after that a part is halved. The periods touch but never overlap, so no document is counted twice.
    """
    start, end = D.parse(t.start_date), D.parse(t.end_date)
    if not start or not end or (end - start).days < 2 * MIN_PART_DAYS:
        return [], "the period is already too short to split"
    root = t
    while root.parent_id and db.get(ECTask, root.parent_id):
        root = db.get(ECTask, root.parent_id)
    tree, leaves = [root.id], 0
    while tree:  # how many parts this search already has
        kids = db.query(ECTask).filter(ECTask.parent_id.in_(tree)).all()
        leaves += sum(1 for k in kids if k.status != "split")
        tree = [k.id for k in kids]
    if max(1, leaves) + 1 > max_parts:
        return [], f"it would need more than {max_parts} parts (Settings, EC search)"
    cut = start + (end - start) / 2
    names = ("newer half", "older half")
    if not t.parent_id and launch:
        c = launch - timedelta(days=182)
        if (c - start).days >= MIN_PART_DAYS and (end - c).days >= MIN_PART_DAYS:
            cut, names = c, ("sales since launch", HISTORY)
    ids = []
    for k, (a, b) in enumerate(((cut, end), (start, cut - timedelta(days=1)))):
        kid = ECTask(analysis_id=t.analysis_id, layout_id=t.layout_id, zone=t.zone, district=t.district, sro=t.sro, items=list(t.items or []),
                     start_date=D.fmt(a), end_date=D.fmt(b), req_start=D.fmt(a), req_end=D.fmt(b), signature=f"split-{t.id}-{k}", parent_id=t.id, vtype=t.vtype,
                     part=(names[k] if not t.parent_id else f"{t.part}, {names[k]}")[:60])
        if kid.part == HISTORY and not history:
            kid.status, kid.message, kid.searched_at = "empty", "Not searched: the old land history is switched off in Settings", now()
        db.add(kid)
        db.flush()
        if kid.status != "empty":
            ids.append(kid.id)
    t.status, t.message = "split", "More than 200 entries, so it is searched in shorter periods"
    t.entry_count, t.pdf_path = 0, ""
    db.query(ECEntry).filter_by(task_id=t.id).delete()
    return ids, ""


def delete_analysis(db, a: Analysis) -> None:
    """Stop it if it runs, then remove it with its layouts, EC rows, log and downloaded ECs (they hold personal data)."""
    aid = a.id
    jobs.cancel(aid)
    broker.cancel_analysis(aid)
    for model in (ECEntry, ECTask, Layout, Event, CaptchaRequest):
        db.query(model).filter_by(analysis_id=aid).delete()
    db.delete(a)
    db.commit()
    shutil.rmtree(_ec_dir(aid), ignore_errors=True)


def _ec_dir(aid: str) -> Path:
    return env().data_dir / "ec" / aid


def _leave_nothing(aid: str) -> None:
    """The end of a job: when its analysis was deleted while it ran, a file it still wrote goes too."""
    with session_scope() as db:
        gone = db.get(Analysis, aid) is None
    if gone:
        shutil.rmtree(_ec_dir(aid), ignore_errors=True)


def _forget_source(db, lay: Layout, source: str, keep: tuple[str, ...] = ()) -> None:
    """Empties the fields that came from one source, and fills them from the registration again where it says something."""
    prov = dict(lay.provenance or {})
    for k in [k for k, v in prov.items() if (v or {}).get("source") == source and k not in keep and k in Layout.__table__.columns]:
        setattr(lay, k, "" if isinstance(Layout.__table__.columns[k].type, String) else None)
        prov.pop(k)
    lay.provenance = prov
    r = db.get(ReraProject, lay.rera_no) if lay.rera_no else None
    if r is not None:
        _apply(lay, tnrera.rera_to_layout_fields(r), "rera", "https://rera.tn.gov.in/registered-layout/tn", 1.0)


def delete_ec_run(db, a: Analysis) -> None:
    """Only the EC part goes: the searches, the sales read from them and the downloaded files. The layouts, their search plans and everything
    from websites stay. The analysis waits to be run again. Not for an analysis that is running."""
    for model in (ECEntry, ECTask, CaptchaRequest):
        db.query(model).filter_by(analysis_id=a.id).delete()
    for lay in db.query(Layout).filter_by(analysis_id=a.id).all():
        _forget_source(db, lay, "derived")
        lay.metrics = {}
    a.status, a.stage, a.stage_progress, a.progress, a.error, a.then_run, a.restarts = "draft", "", 0.0, 0.0, "", False, 0
    db.commit()
    shutil.rmtree(_ec_dir(a.id), ignore_errors=True)


WEB_NOTES = ("Web sources: ", "Sources disagree: ", "Listing sites say ")


def delete_web_run(db, a: Analysis, s: dict[str, Any]) -> None:
    """Only what websites said goes: the prices and the details of the layouts. What a person typed, the registrations and the ECs stay, and so
    do a layout's survey numbers and village, because its EC was searched with them. Not for an analysis that is running."""
    a.area_price = {}
    for lay in db.query(Layout).filter_by(analysis_id=a.id).all():
        _forget_source(db, lay, "web", keep=("survey_numbers", "village"))
        lay.notes = "\n".join(x for x in (lay.notes or "").split("\n") if not x.startswith(WEB_NOTES))
        if lay.metrics:
            recompute_layout(db, lay, s)
    db.commit()


def _leaves(tasks: list[ECTask], root: ECTask) -> tuple[set[str], list[ECTask]]:
    """(every id in this search's tree, the parts that are really searched)."""
    ids, out, todo = {root.id}, [], [root]
    while todo:
        t = todo.pop()
        kids = [k for k in tasks if k.parent_id == t.id]
        if t.status == "split" and kids:
            ids |= {k.id for k in kids}
            todo += kids
        else:
            out.append(t)
    return ids, out


def _item(village: str, survey: Any) -> dict[str, str]:
    """One line of the portal's form: '91/3' goes in as survey number 91 with sub-division 3."""
    no, _, sub = tnrera.survey_token(str(survey)).replace(" ", "").partition("/")
    return {"village": village, "survey": no, "sub": sub}


def build_tasks(analysis_id: str, s: dict[str, Any]) -> list[str]:
    """Turn every layout's plan into ECTask rows; returns the searches to run or reuse. Finished searches are reused (Settings:
    for how long), failed ones run again, and one that is known to be too big is split at once, without wasting a CAPTCHA on it."""
    max_v = int(s["ec.max_villages"])
    vtype = str(s["ec.village_type"])
    keep: set[str] = set()
    run_ids: list[str] = []
    with session_scope() as db:
        existing = db.query(ECTask).filter_by(analysis_id=analysis_id).all()
        layouts = db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).order_by(Layout.sort).all()
        for lay in layouts:
            # EC period = launch date minus N years .. yesterday (each village's available data is applied on the portal)
            d_start, d_end, _why = D.desired_window(lay.launch_date, int(s["ec.years_before_launch"]), str(s["ec.start_date"]), str(s["ec.end_date"]))
            start, end = D.fmt(d_start), D.fmt(d_end)
            for entry in lay.plan or []:
                if not (entry.get("sro") and entry.get("zone") and entry.get("district")):
                    continue
                vills = [v for v in entry.get("villages", []) if v.get("village") and v.get("surveys")]
                for chunk_start in range(0, len(vills), max_v):
                    chunk = vills[chunk_start : chunk_start + max_v]
                    items = [_item(v["village"], sv) for v in chunk for sv in v["surveys"]]
                    sig = _signature(entry["zone"], entry["district"], entry["sro"], items, start, end, s["ec.village_type"])
                    t = _find_previous(existing, lay, entry, items, sig, vtype, d_start, int(s["ec.reuse_days"]))
                    if t is None:
                        t = ECTask(analysis_id=analysis_id, layout_id=lay.id, zone=entry["zone"], district=entry["district"], vtype=vtype,
                                   sro=entry["sro"], items=items, start_date=start, end_date=end, req_start=start, req_end=end, signature=sig)
                        db.add(t)
                        db.flush()
                        existing.append(t)
                    elif t.status == "failed" and TOO_MANY.search(t.message or "") and len(t.items or []) > len(items):
                        t.items, t.signature = items, sig  # it had survey numbers that are not this layout's: without them it may fit
                    elif t.status == "failed" and TOO_MANY.search(t.message or ""):
                        split_task(db, t, lay.launch_date, int(s["ec.max_parts"]), bool(s["ec.split_history"]))
                        existing = db.query(ECTask).filter_by(analysis_id=analysis_id).all()
                    ids, leaves = _leaves(existing, t)
                    for leaf in list(leaves):  # a part that itself turned out too big last time
                        if leaf.parent_id and leaf.status == "failed" and TOO_MANY.search(leaf.message or ""):
                            split_task(db, leaf, lay.launch_date, int(s["ec.max_parts"]), bool(s["ec.split_history"]))
                            existing = db.query(ECTask).filter_by(analysis_id=analysis_id).all()
                            ids, leaves = _leaves(existing, t)
                    for leaf in leaves:
                        if leaf.status not in ("done", "empty"):
                            leaf.status, leaf.message = "pending", ""
                    keep |= ids
                    run_ids += [x.id for x in leaves if x.id not in run_ids]
        for t in db.query(ECTask).filter_by(analysis_id=analysis_id).all():
            if t.id not in keep and not t.signature.startswith("upload-"):  # an uploaded EC is not part of the plan: never drop it
                _drop_task(db, t)
        parts = {t.id: t.part.startswith(HISTORY) for t in db.query(ECTask).filter_by(analysis_id=analysis_id).all()}
    return sorted(run_ids, key=lambda i: parts.get(i, False))  # every layout's recent sales first, old land history last


def forget_searches(analysis_id: str) -> int:
    """Start over: every downloaded search is dropped (uploaded ECs stay), so the next run asks the portal again."""
    with session_scope() as db:
        old = [t for t in db.query(ECTask).filter_by(analysis_id=analysis_id).all() if not t.signature.startswith("upload-")]
        for t in old:
            _drop_task(db, t)
        return len(old)


def _open_searches(analysis_id: str) -> list[str]:
    """The searches of an interrupted run that were not done yet, in the order of a normal run. Failed and skipped ones had their turn."""
    with session_scope() as db:
        rows = db.query(ECTask).filter_by(analysis_id=analysis_id, status="pending").all()
        order = {l.id: l.sort for l in db.query(Layout).filter_by(analysis_id=analysis_id).all()}
        return [t.id for t in sorted(rows, key=lambda t: (t.part.startswith(HISTORY), order.get(t.layout_id, 0)))]


def run_analysis(analysis_id: str, cancel: threading.Event, resume: bool = False) -> None:
    """Run the searches of the plan. resume = go on with a run that a restart of the server interrupted."""
    try:
        with session_scope() as db:
            a = db.get(Analysis, analysis_id)
            s = effective(db, a.overrides)
            resume = resume and a.stage in RUN_STAGES  # before that, the searches were not written down yet
            a.then_run = False
        task_ids = _open_searches(analysis_id) if resume else build_tasks(analysis_id, s)
        if not task_ids and not resume:
            raise plain.PlotWiseError("No layout could be searched: the sub-registrar office, the village or the survey numbers are missing. Fill them in on the Plan tab of the analysis, then run it")
        set_progress(analysis_id, "ec_fetch", 0.0, status="running", error="")
        emit(analysis_id, "ec_fetch", f"{len(task_ids)} EC searches left" if resume else f"{len(task_ids)} EC searches planned")
        _stage_fetch(analysis_id, task_ids, s, cancel)
        _stage_parse(analysis_id, s, cancel)
        _stage_enrich(analysis_id, s, cancel)
        _stage_analyze(analysis_id, s, cancel)
        _stage_export(analysis_id, s)
        with session_scope() as db:
            got_data = db.query(ECEntry).filter_by(analysis_id=analysis_id).count() > 0
            tasks = db.query(ECTask).filter(ECTask.analysis_id == analysis_id, ECTask.status != "split").all()
            answered = bool(tasks) and all(t.status in ("done", "empty") for t in tasks)  # the portal answered everything: no registrations is a result too
            why = "" if got_data or answered else ec_gaps.why_nothing(tasks)
            db.get(Analysis, analysis_id).restarts = 0
        if got_data or answered:
            set_progress(analysis_id, "export", 1.0, status="review")
            emit(analysis_id, "export", "Analysis ready — review it and download the Excel" if got_data else "Every search is finished: the portal has no registrations for these layouts", level="ok")
        else:
            # nothing was retrieved (all searches skipped/failed): back to the plan so the run can simply be repeated
            set_progress(analysis_id, "plan", 1.0, status="plan_ready")
            emit(analysis_id, "export", f"No EC came in: {why}. Press Run to try the searches again.", level="warn")
    except Cancelled:
        broker.cancel_analysis(analysis_id)
        if jobs.stopping:
            return
        set_progress(analysis_id, status="cancelled")
        emit(analysis_id, "", "Cancelled", level="warn")
    except Exception as e:  # noqa: BLE001
        why = plain.run(e)
        set_progress(analysis_id, status="failed", error=why)
        emit(analysis_id, "", f"The EC run stopped. {why}", level="error")
    finally:
        _leave_nothing(analysis_id)


class DayLimit:
    """Stops the searches of a run like a cancel does, also when the portal says that the day's searches are used up."""

    def __init__(self, cancel: threading.Event) -> None:
        self._cancel, self.why = cancel, ""

    def is_set(self) -> bool:
        return bool(self.why) or self._cancel.is_set()


def _stage_fetch(analysis_id: str, task_ids: list[str], s: dict[str, Any], cancel: threading.Event) -> None:
    todo = []
    with session_scope() as db:
        for tid in task_ids:
            t = db.get(ECTask, tid)
            if t.status in ("done", "empty"):
                continue
            todo.append(tid)
    already = len(task_ids) - len(todo)
    if already:
        emit(analysis_id, "ec_fetch", f"{already} searches already done — reusing them")
    done, total = already, len(task_ids)
    set_progress(analysis_id, "ec_fetch", done / max(1, total))
    limit = DayLimit(cancel)
    with ThreadPoolExecutor(max_workers=int(s["ec.concurrency"])) as pool:
        futs = set([pool.submit(_run_task, analysis_id, tid, s, limit) for tid in todo])  # a list first: submitted in this order
        while futs:
            finished, futs = wait(futs, return_when=FIRST_COMPLETED)
            for f in finished:
                parts = f.result() or []
                if parts and not limit.is_set():  # too many entries: its shorter periods join the queue
                    total += len(parts) - 1
                    futs |= set([pool.submit(_run_task, analysis_id, tid, s, limit) for tid in parts])
                else:
                    done += 1
            set_progress(analysis_id, "ec_fetch", done / max(1, total))
            _check(cancel)
    if limit.why:  # the others would only waste a CAPTCHA each
        with session_scope() as db:
            for t in db.query(ECTask).filter(ECTask.analysis_id == analysis_id, ECTask.status == "pending").all():
                t.status, t.message = "failed", limit.why
        emit(analysis_id, "ec_fetch", limit.why, level="error")
    with session_scope() as db:
        failed = db.query(ECTask).filter(ECTask.analysis_id == analysis_id, ECTask.status.in_(("failed", "skipped"))).count()
    if failed:
        emit(analysis_id, "ec_fetch", f"{failed} searches did not finish — you can re-run to retry them", level="warn")


def _next_office(db, t: ECTask, vtype: str) -> str:
    """Villages were moved between registration offices: the old one has nothing after the move ('the portal's data ends 31-Oct-1996'). When
    exactly one other office of the same district has a village of this name, the search and the plan go there. Its name, or '' when a person
    chose the office or several would fit (two villages can have one name). The office asked first stays as an alternative."""
    lay = db.get(Layout, t.layout_id)
    if (lay.provenance or {}).get("plan", {}).get("source") == "user" or t.part or len({x["village"] for x in t.items or []}) != 1:
        return ""
    name, plan = t.items[0]["village"], [dict(e) for e in lay.plan or []]
    for e in plan:
        if e.get("sro") != t.sro or [v.get("village") for v in e.get("villages") or []] != [name]:
            continue
        others_ = [a for a in e.get("alternatives") or [] if geo.norm_place(a["village"]) == geo.norm_place(name) and a["district"] == e["district"] and a["sro"] not in (e.get("tried") or [])]
        if len({a["sro"] for a in others_}) != 1:
            return ""
        new = others_[0]
        old = {"village": name, "zone": e["zone"], "district": e["district"], "sro": e["sro"], "score": e.get("confidence"), "confidence": e.get("confidence")}
        e.update(zone=new["zone"], district=new["district"], sro=new["sro"], villages=[{**e["villages"][0], "village": new["village"]}], tried=[*(e.get("tried") or []), t.sro],
                 alternatives=[old, *(a for a in e["alternatives"] if a is not new)], note=f"The {t.sro} office has no data for this period, so {new['sro']} is searched")
        lay.plan = plan
        t.zone, t.district, t.sro, t.items = new["zone"], new["district"], new["sro"], [{**x, "village": new["village"]} for x in t.items]
        t.start_date, t.end_date, t.status, t.message = t.req_start, t.req_end, "pending", ""
        t.signature = _signature(t.zone, t.district, t.sro, t.items, t.start_date, t.end_date, vtype)
        return t.sro
    return ""


def _run_task(analysis_id: str, task_id: str, s: dict[str, Any], cancel: DayLimit) -> list[str]:
    """Run one search. Returns the shorter searches that replace it when the portal says it has more than 200 entries."""
    if cancel.is_set():
        return []
    with session_scope() as db:
        t = db.get(ECTask, task_id)
        lay = db.get(Layout, t.layout_id)
        label = f"{lay.project_name} · {t.sro}" + (f" · {t.part} ({t.start_date} to {t.end_date})" if t.part else "")
        launch = lay.launch_date
        spec = ECRunSpec(zone=t.zone, district=t.district, sro=t.sro, items=list(t.items), start_date=t.start_date,
                         end_date=t.end_date, village_type=str(s["ec.village_type"]))
        t.status, t.attempts, t.message = "running", t.attempts + 1, ""

    renew_s = float(s["ec.captcha_renew_min"]) * 60
    until: list[float] = []  # when the wait for a CAPTCHA ends: a new picture does not make it longer

    def ask(png: bytes, attempt: int):
        _set_task(task_id, status="captcha")
        if until:
            ans = broker.ask_again(analysis_id, task_id, label, png, attempt, cancel.is_set, max(0.0, until[0] - time.time()), renew_s=renew_s)
        else:
            until.append(time.time() + int(s["ec.captcha_wait_min"]) * 60)
            ans = broker.request(analysis_id, task_id, label, png, attempt, cancel.is_set, int(s["ec.captcha_wait_min"]) * 60, renew_s=renew_s)
        if ans.action != "renew":
            until.clear()
        _set_task(task_id, status="running")
        return ans

    def log(msg: str) -> None:
        emit(analysis_id, "ec_fetch", f"{label}: {msg}")

    opts = ECRunOptions(out_dir=env().data_dir / "ec" / analysis_id, basename=task_id, headless=bool(s["browser.headless"]),
                        timeout_s=int(s["ec.timeout_s"]), captcha_retries=int(s["ec.captcha_retries"]))
    res = run_ec_search(spec, opts, ask, log, cancel.is_set)
    if res.status == "too_many":
        if res.start_used:
            _set_task(task_id, start_date=res.start_used, end_date=res.end_used)
        with session_scope() as db:
            parts, why = split_task(db, db.get(ECTask, task_id), launch, int(s["ec.max_parts"]), bool(s["ec.split_history"]))
        if parts:
            emit(analysis_id, "ec_fetch", f"{label}: more than 200 entries, which the portal only sends by email. Searching "
                                          f"{'two shorter periods' if len(parts) > 1 else 'only the period since the launch'} instead (one CAPTCHA each)", level="warn")
            return parts
        res.status, res.message = "failed", f"More than 200 entries, and {why}"
    if res.status == "empty" and res.message.startswith("No portal data"):
        with session_scope() as db:
            there = _next_office(db, db.get(ECTask, task_id), vtype=str(s["ec.village_type"]))
        if there:
            emit(analysis_id, "ec_fetch", f"{label}: {res.message}. The {there} office has this village too, asking there", level="info")
            return [task_id]
    if res.status == "limit":
        cancel.why = cancel.why or res.message
        res.status = "failed"
    level = {"done": "ok", "empty": "info"}.get(res.status, "warn" if res.status in ("skipped", "cancelled") else "error")
    emit(analysis_id, "ec_fetch", f"{label}: {res.message}", level=level)
    status = {"cancelled": "pending"}.get(res.status, res.status)
    extra = {"start_date": res.start_used, "end_date": res.end_used} if res.start_used else {}
    if status in ("done", "empty"):
        extra["searched_at"] = now()
    _set_task(task_id, status=status, message=res.message, pdf_path=res.pdf_path, html_path=res.html_path, **extra)
    return []


def _set_task(task_id: str, **fields: Any) -> None:
    with session_scope() as db:
        t = db.get(ECTask, task_id)
        if t:
            for k, v in fields.items():
                setattr(t, k, v)


def store_parsed(db, analysis_id: str, layout_id: str, task_id: str, parsed: ParsedEC) -> int:
    db.query(ECEntry).filter_by(analysis_id=analysis_id, task_id=task_id).delete()
    for e in parsed.entries:
        db.add(ECEntry(
            analysis_id=analysis_id, layout_id=layout_id, task_id=task_id, serial=e.serial, doc_no=e.doc_no, doc_year=e.doc_year,
            nature=e.nature, reg_date=e.reg_date, exec_date=e.exec_date, executants=e.executants, claimants=e.claimants,
            consideration=e.consideration, market_value=e.market_value, property_type=e.property_type, village=e.village,
            survey_extent=e.survey_extent, area_sqft=e.area_sqft, plot_nos=e.plot_nos, layout_name=e.layout_name,
            pr_numbers=e.pr_numbers, remarks=e.remarks,
        ))
    return len(parsed.entries)


def _registration(db, lay: Layout) -> Any:
    """Who sells the layout, since when and how many plots: from TNRERA, or from CMDA's approval (without a name: then the sellers of the
    plots show it). None for a layout known from websites or typed in."""
    if lay.rera_no:
        return db.get(ReraProject, lay.rera_no)
    o = db.get(OtherLayout, lay.other_key) if lay.other_key and lay.source == "cmda" else None
    if o is None:
        return None
    return SimpleNamespace(promoter=lay.developer or "", plots=o.plots, reg_date=o.approved or (date(o.year, 1, 1) if o.year else None))  # no plot is sold before the approval


def recompute_layout(db, lay: Layout, s: dict[str, Any]) -> dict[str, Any]:
    db.flush()  # sessions have autoflush off: make sure just-added entries are visible to the query below
    entries = db.query(ECEntry).filter_by(layout_id=lay.id).all()
    fill_prices(entries, s)
    r = _registration(db, lay)
    info = classify_first_sales(entries, s, lay.project_name, r.promoter if r else lay.developer, r.reg_date if r else None,
                                lay.launched_units or (r.plots if r else None), list(lay.survey_numbers or []))
    m = compute_metrics(entries, s)
    m["left_out"] = {k: info[k] for k in ("before", "other_layout", "resale")}
    m["unsure"] = info["strict"] or info["over"]  # this EC mixes several layouts and most deeds do not say which: the count may be incomplete
    since = r.reg_date if r else None
    # the portal has no computer data at all for some villages: such a search ends as "empty" but it is not "0 sold"
    tasks = db.query(ECTask).filter(ECTask.layout_id == lay.id, ECTask.status != "split").all()
    searches = [(t.status, D.parse(t.end_date)) for t in tasks if not ec_gaps.no_portal_data(t)]
    until = max((e for st, e in searches if st in ("done", "empty") and e), default=None)
    m["since"], m["until"] = since.isoformat() if since else None, until.isoformat() if until else None
    m["partial"] = any(st not in ("done", "empty") and (not since or not e or e >= since) for st, e in searches)
    # No EC arrived for this layout (its searches failed or were skipped): then "0 sold" is not a finding and must not look like one.
    m["no_data"] = not entries and not any(st in ("done", "empty") for st, _ in searches)
    m["no_portal_data"] = not entries and bool(tasks) and not searches  # nothing to run again: the portal has nothing for this village
    apply_metrics(lay, m)
    return m


def own_entries(db, lay: Layout, entries: list[ECEntry], s: dict[str, Any]) -> dict[str, str]:
    """{entry id: why} for the EC entries that are about this layout itself."""
    r = _registration(db, lay)
    return belongs(entries, s, lay.project_name, r.promoter if r else lay.developer, lay.launched_units or (r.plots if r else None), list(lay.survey_numbers or []))


def recount_old() -> int:
    """After an update that changed how sold plots are counted: every layout with an EC is counted again from its stored deeds."""
    n = 0
    with session_scope() as db:
        for a in db.query(Analysis).filter(Analysis.status.notin_(("preparing", "running"))).all():
            s = None
            for lay in db.query(Layout).filter_by(analysis_id=a.id).all():
                if lay.metrics and lay.metrics.get("v") != COUNT_VERSION:
                    s = s or effective(db, a.overrides)
                    recompute_layout(db, lay, s)
                    n += 1
    return n


def _stage_parse(analysis_id: str, s: dict[str, Any], cancel: threading.Event) -> None:
    set_progress(analysis_id, "parse", 0.0)
    with session_scope() as db:
        tasks = db.query(ECTask).filter(ECTask.analysis_id == analysis_id, ECTask.status == "done", ECTask.pdf_path != "",
                                          ~ECTask.signature.like("upload-%")).all()  # uploaded ECs were parsed on upload; keep their rows and edits
        items = [(t.id, t.layout_id, t.pdf_path) for t in tasks]
    for i, (tid, lid, path) in enumerate(items, 1):
        _check(cancel)
        try:
            parsed = parse_ec_pdf(path)
            with session_scope() as db:
                n = store_parsed(db, analysis_id, lid, tid, parsed)
                t = db.get(ECTask, tid)
                t.entry_count = n
                if n == 0:
                    t.status, t.message = "empty", "EC had no entries"
            emit(analysis_id, "parse", f"Parsed {n} entries from {parsed.village or 'EC'} ({parsed.sro})", level="ok")
        except Exception as e:  # noqa: BLE001
            _set_task(tid, status="failed", message=f"Could not parse the EC PDF: {str(e)[:160]}")
            emit(analysis_id, "parse", f"Could not parse EC {tid}: {str(e)[:160]}", level="error")
        set_progress(analysis_id, "parse", i / max(1, len(items)))
    set_progress(analysis_id, "parse", 1.0)
    with session_scope() as db:  # classify now so enrichment only touches relevant names
        for lay in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).all():
            recompute_layout(db, lay, s)


def _stage_enrich(analysis_id: str, s: dict[str, Any], cancel: threading.Event) -> None:
    set_progress(analysis_id, "enrich", 0.0)
    if not (s["sources.gemini"] and s["sources.gemini_translate"] and env().has_gemini):
        emit(analysis_id, "enrich", "Name transliteration skipped (Gemini off or no key)")
        set_progress(analysis_id, "enrich", 1.0)
        return
    with session_scope() as db:
        entries = db.query(ECEntry).filter_by(analysis_id=analysis_id, is_first_sale=True).all()
        names = sorted({n for e in entries for n in (e.executants or []) + (e.claimants or []) if has_tamil(n)})
    if not names:
        set_progress(analysis_id, "enrich", 1.0)
        return
    emit(analysis_id, "enrich", f"Transliterating {len(names)} Tamil names with Gemini")
    try:
        mapping = gemini.transliterate(names, s["gemini.model"])
        with session_scope() as db:
            for e in db.query(ECEntry).filter_by(analysis_id=analysis_id, is_first_sale=True).all():
                e.executants_en = [mapping.get(n, n) for n in e.executants or []]
                e.claimants_en = [mapping.get(n, n) for n in e.claimants or []]
        emit(analysis_id, "enrich", f"Transliterated {len(mapping)} names", level="ok")
    except Exception as e:  # noqa: BLE001
        emit(analysis_id, "enrich", f"Transliteration skipped: {str(e)[:140]}", level="warn")
    set_progress(analysis_id, "enrich", 1.0)


def _stage_analyze(analysis_id: str, s: dict[str, Any], cancel: threading.Event) -> None:
    set_progress(analysis_id, "analyze", 0.0)
    notes: list[str] = []
    with session_scope() as db:
        for lay in db.query(Layout).filter_by(analysis_id=analysis_id, enabled=True).all():
            m = recompute_layout(db, lay, s)
            lay.status = "done"
            notes.append(f"{lay.project_name}: {m['total_sold']} plots sold")
    # Log only after the transaction is committed: writing events from a second connection while this one holds
    # SQLite's single write lock makes the two wait on each other ("database is locked").
    for n in notes:
        emit(analysis_id, "analyze", n, level="ok")
    set_progress(analysis_id, "analyze", 1.0)


def _stage_export(analysis_id: str, s: dict[str, Any]) -> None:
    set_progress(analysis_id, "export", 0.0)
    make_workbook(analysis_id)  # validates the workbook builds; the bytes are rebuilt on download
    set_progress(analysis_id, "export", 1.0)


def make_workbook(analysis_id: str) -> bytes:
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        s = effective(db, a.overrides)
        lays = db.query(Layout).filter_by(analysis_id=analysis_id).order_by(Layout.sort).all()
        entries: dict[str, list[ECEntry]] = {}
        for e in db.query(ECEntry).filter_by(analysis_id=analysis_id).all():
            entries.setdefault(e.layout_id, []).append(e)
        lead = db.query(Lead).filter_by(analysis_id=analysis_id).first()
        own = {k: v for l in lays for k, v in own_entries(db, l, entries.get(l.id, []), s).items()}
        return build_workbook(a, lays, entries, s, land=(lead.class_metrics or {}).get("pace") if lead else None, own=own)


# ====================================================================== startup recovery
MAX_RESTARTS = 3
RUN_STAGES = ("ec_fetch", "parse", "enrich", "analyze")
INTERRUPTED = "Stopped by a server restart. Press Prepare or Run again: finished searches are kept."


def recover_after_restart() -> list[tuple[str, str]]:
    """Put what a restart interrupted in order. Returns [(analysis id, "prepare" | "lead" | "run")]: what should go on by itself."""
    again: list[tuple[str, str]] = []
    jobs.stopping = False
    with session_scope() as db:
        for t in db.query(ECTask).filter(ECTask.status.in_(("running", "captcha"))).all():
            t.status = "pending"
        for t in db.query(ECTask).filter(ECTask.status == "failed").all():
            if ec_gaps.old_no_data(t) and len({i.get("village") for i in t.items or []}) == 1:
                t.status, t.message = "empty", NO_DATA
        for a in db.query(Analysis).filter(Analysis.status.in_(("preparing", "running", "plan_ready"))).all():
            if a.status == "plan_ready" and not a.then_run:
                continue  # waits for a person to press Run
            a.restarts = (a.restarts or 0) + 1
            if a.restarts > MAX_RESTARTS:
                a.status, a.error, a.restarts, a.then_run = "failed", INTERRUPTED, 0, False
                continue
            again.append((a.id, "run" if a.status == "running" else "lead" if a.then_run else "prepare"))
    broker.expire_stale()
    return again


def resume(again: list[tuple[str, str]]) -> int:
    """Go on with interrupted analyses. A search that waited for its CAPTCHA asks for a new one."""
    n = 0
    for aid, what in again:
        fn: Callable[[threading.Event], None] = {
            "run": lambda ev, aid=aid: run_analysis(aid, ev, resume=True),
            "lead": lambda ev, aid=aid: prepare_then_run(aid, ev),
            "prepare": lambda ev, aid=aid: prepare(aid, ev),
        }[what]
        emit(aid, "", "The server restarted. Going on where it stopped", level="warn")
        n += 1 if jobs.start(aid, fn) else 0
    return n
