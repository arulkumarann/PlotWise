"""Good / Mid / Bad for a lead, from its EC analysis.

The class is decided by fixed rules (all numbers live in Settings, group "Lead class"), so the same lead always gets the same
class. Gemini only writes the one-line reason afterwards and can never change the class.

  website price      = the middle asking price of plots advertised around the land, plus the nearby layouts' own advertised prices
  registered price   = per nearby layout, the average price per sqft in its sale deeds (latest quarters with sales, only layouts that
                       sold recently); then the middle value across those layouts. Usually close to the government guideline value.
  nearby plot price  = the website price, or the registered price when too few adverts are found (Settings can change this)
  outright (OR)      = asking land price per sqft  / nearby plot price
  joint venture (JV) = landowner share x saleable share x nearby plot price  / nearby plot price  (= share x saleable share)
  Good if that is <= good limit, Mid if <= mid limit, else Bad.
  Then, if switched on: slow nearby sales and a narrow road each lower the class one step.
"""
from __future__ import annotations

import re
import statistics
from datetime import date
from typing import Any, Callable
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from ..models import Analysis, ECTask, Layout, Lead, now
from ..settings_schema import effective
from . import lead_fields as F
from .websearch import plain_name
from .analytics import from_qindex, qindex, qkey, quarter_of

ORDER = ["bad", "mid", "good"]
LABEL = {"good": "Good", "mid": "Mid", "bad": "Bad", "": "Not classified"}


def _window(today: date, n: int, basis: str) -> set[str]:
    end = qindex(*quarter_of(today, basis))
    return {qkey(*from_qindex(i)) for i in range(end - n + 1, end + 1)}


def _advertised(l: Layout) -> int | None:
    """A layout's own current price when it came from a web page or was typed in ('4500-5000' -> 4750). EC-derived prices do not count."""
    if ((l.provenance or {}).get("current_bsp") or {}).get("source") not in ("web", "user"):
        return None
    v = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", (l.current_bsp or "").replace(",", ""))][:2]
    v = [x for x in v if 200 <= x <= 50000]
    return round(sum(v) / len(v)) if v else None


def web_price(layouts: list[Layout], area: dict[str, Any] | None) -> dict[str, Any]:
    """Every asking price found on websites, one line each with its link, and the middle one."""
    out = [dict(x) for x in (area or {}).get("listings") or []]
    seen: set[tuple] = set()
    for l in layouts:
        p = _advertised(l) if l.enabled and l.role != "subject" else None
        if p and (plain_name(l.project_name).lower(), p) not in seen:  # phases of one development share one price: it counts once
            seen.add((plain_name(l.project_name).lower(), p))
            url = ((l.provenance or {}).get("current_bsp") or {}).get("url") or ""
            out.append({"ppsf": p, "sqft": None, "total": None, "place": l.project_name, "site": urlparse(url).netloc.removeprefix("www.") or "typed by you", "url": url})
    v = [x["ppsf"] for x in out]
    return {"median": round(statistics.median(v)) if v else None, "n": len(v), "low": min(v, default=None), "high": max(v, default=None),
            "sites": sorted({x["site"] for x in out}), "listings": sorted(out, key=lambda x: x["ppsf"])[:60], "at": (area or {}).get("at")}


def benchmark(layouts: list[Layout], s: dict[str, Any], today: date | None = None, area: dict[str, Any] | None = None, unfinished: int = 0) -> dict[str, Any]:
    """Price and sales pace around a subject, from the finished analysis of its nearby layouts and from websites.
    `unfinished` = EC searches that did not finish: then few sales may only mean missing data."""
    today = today or date.today()
    basis = str(s.get("excel.quarter_basis", "calendar"))
    n_q = max(1, int(s["leads.price_quarters"]))
    cutoff_months = int(s["leads.recent_months"])
    peers = [l for l in layouts if l.enabled and l.role != "subject"]
    win = _window(today, max(1, int(s["leads.slow_window_quarters"])), basis)
    prices: list[float] = []
    rows: list[dict[str, Any]] = []
    units_recent = 0
    for l in peers:
        m = l.metrics or {}
        ppsf = {k: v for k, v in (m.get("ppsf") or {}).items() if v}
        units_recent += sum(n for k, n in (m.get("units") or {}).items() if k in win)
        row = {"layout": l.project_name, "distance_km": l.distance_km, "price": None, "last_sale": m.get("last_sale"), "counted": False,
               "units": m.get("total_sold") or 0}
        if ppsf:
            latest = sorted(ppsf)[-n_q:]
            row["price"] = round(sum(ppsf[k] for k in latest) / len(latest))
            ls = m.get("last_sale")
            recent = False
            if ls:
                y, mo, d = (int(x) for x in ls.split("-"))
                age = (today.year - y) * 12 + (today.month - mo)
                recent = age <= cutoff_months
            row["counted"] = recent
            if recent:
                prices.append(row["price"])
        rows.append(row)
    ec = round(statistics.median(prices)) if len(prices) >= int(s["leads.min_comparables"]) else None
    web = web_price(peers, area)
    usable = web["median"] if web["n"] >= int(s["leads.web_min_listings"]) else None
    how = str(s["leads.price_source"])
    if how == "ec":
        source = "ec"
    elif how == "higher":
        source = "web" if (usable or 0) >= (ec or 0) and usable else "ec"
    else:
        source = "web" if usable else "ec"
    return {
        "market_ppsf": usable if source == "web" else ec,
        "price_source": source,
        "ec_ppsf": round(statistics.median(prices)) if prices else None,
        "web": web,
        "unfinished": unfinished,
        "comparables": len(prices),
        "layouts": len(peers),
        "with_sales": sum(1 for r in rows if r["price"]),
        "units_recent": units_recent,
        "window_quarters": len(win),
        "rows": rows,
    }


def _down(c: str) -> str:
    return ORDER[max(0, ORDER.index(c) - 1)]


def rule(lead: dict[str, Any], bench: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
    """The decision. Returns {cls, ratio_pct, facts[], needs}. cls is '' when it cannot be decided, and `needs` says what is missing."""
    facts: list[str] = []
    out: dict[str, Any] = {"cls": "", "ratio_pct": None, "facts": facts, "needs": ""}
    mp = bench.get("market_ppsf")
    web, ec = bench.get("web") or {}, bench.get("ec_ppsf")
    if not mp or (bench.get("price_source") != "web" and bench.get("comparables", 0) < int(s["leads.min_comparables"])):
        out["needs"] = (f"Not enough nearby prices to compare: {web.get('n', 0)} on websites ({int(s['leads.web_min_listings'])} needed) and "
                        f"{bench.get('comparables', 0)} layouts with recent registered sales ({int(s['leads.min_comparables'])} needed)")
        return out
    if bench.get("price_source") == "web":
        facts.append(f"Websites ask about Rs {mp:,.0f} per sqft for plots nearby (middle of {web['n']} adverts, Rs {web['low']:,} to {web['high']:,}, "
                     f"on {', '.join(web['sites'][:3])})")
        if ec:
            facts.append(f"Registered EC price: about Rs {ec:,.0f} per sqft. Not used, because deeds usually show the guideline value, not the real price")
    else:
        facts.append(f"Registered EC price of nearby plots: about Rs {mp:,.0f} per sqft ({bench['comparables']} layouts)"
                     + (". Too few website prices were found; EC prices are usually lower than the market, so this class may be too strict"
                        if str(s["leads.price_source"]) != "ec" else ""))
    deal = lead.get("deal_type") or ""
    if deal == "JV":
        share = lead.get("landowner_share_pct")
        if share is None:
            out["needs"] = "JV: type the landowner's share on the lead page (the chat does not say which side of the ratio is whose)"
            return out
        saleable = float(s["leads.saleable_pct"])
        ratio = share * saleable / 100.0
        implied = mp * ratio / 100.0
        facts.append(f"JV: landowner share {share:g}% of about {saleable:g}% saleable land = about Rs {implied:,.0f} per sqft of land, {ratio:.0f}% of the plot price")
    else:
        ask = lead.get("ask_per_sqft")
        if not ask:
            out["needs"] = "No asking price per sqft: add the price (or the extent for a total price)" if deal != "JV" else ""
            return out
        ratio = ask / mp * 100.0
        facts.append(f"Asking Rs {ask:,.0f} per sqft of land is {ratio:.0f}% of the nearby plot price")
    out["ratio_pct"] = round(ratio, 1)
    good, mid = float(s["leads.good_max_pct"]), float(s["leads.mid_max_pct"])
    cls = "good" if ratio <= good else "mid" if ratio <= mid else "bad"
    facts.append(f"{ratio:.0f}% against limits of {good:g}% (Good) and {mid:g}% (Mid) gives {LABEL[cls]}")
    if s["leads.slow_check"]:
        need, got = int(s["leads.slow_min_units"]), int(bench.get("units_recent", 0))
        if got < need and bench.get("unfinished"):
            facts.append(f"Sales pace not judged: {bench['unfinished']} EC search(es) did not finish, so the count so far ({got} sold) may be too low")
        elif got < need:
            lowered = _down(cls)
            facts.append(f"Slow nearby sales: {got} plots sold in the last {bench.get('window_quarters')} quarters, fewer than {need}"
                         + (f", so lowered to {LABEL[lowered]}" if lowered != cls else ""))
            cls = lowered
        else:
            facts.append(f"Nearby sales are healthy: {got} plots in the last {bench.get('window_quarters')} quarters")
    if s["leads.road_check"]:
        ft = F.road_feet(lead.get("road_width") or "")
        mn = float(s["leads.min_road_ft"])
        if ft is not None and ft < mn:
            lowered = _down(cls)
            facts.append(f"Narrow road: {ft:g} ft, below {mn:g} ft" + (f", so lowered to {LABEL[lowered]}" if lowered != cls else ""))
            cls = lowered
    out["cls"] = cls
    return out


def _explain_prompt(lead: dict[str, Any], decision: dict[str, Any]) -> str:
    return ("Write ONE short plain sentence (max 30 words) telling a land buyer why this land lead was classed "
            f"{LABEL[decision['cls']]}. Use only these facts, no new numbers, do not change the class.\n"
            f"Lead: {lead.get('land_details', '')[:200]} ({lead.get('land_extent', '')}).\n- " + "\n- ".join(decision["facts"]))


def _gemini_explain(prompt: str, model: str) -> str:
    from . import gemini

    text, _ = gemini._generate(prompt, model, search=False, json_mode=False, temperature=0.2)
    return " ".join(text.split()).strip('"')[:300]


def lead_values(L: Lead) -> dict[str, Any]:
    return {"deal_type": L.deal_type, "ask_per_sqft": L.ask_per_sqft, "landowner_share_pct": L.landowner_share_pct,
            "road_width": L.road_width, "land_details": L.land_details, "land_extent": L.land_extent}


def classify_lead(db: Session, L: Lead, explain: Callable[[str, str], str] | None = None, today: date | None = None, force: bool = False) -> str:
    """Work out and store the class from the lead's analysis. A class set by hand is kept unless force=True."""
    if L.class_by == "manual" and not force:
        return L.lead_class
    s = effective(db)
    a = db.get(Analysis, L.analysis_id) if L.analysis_id else None
    if a is None:
        L.lead_class, L.class_by, L.class_reason = "", "", "No EC analysis yet"
        L.class_metrics = {}
        return ""
    lays = db.query(Layout).filter_by(analysis_id=a.id).all()
    unfinished = db.query(ECTask).filter(ECTask.analysis_id == a.id, ECTask.status.in_(("failed", "skipped", "pending"))).count()
    bench = benchmark(lays, s, today, a.area_price, unfinished)
    lv = lead_values(L)
    dec = rule(lv, bench, s)
    L.lead_class, L.class_by, L.classified_at = dec["cls"], "auto", now()
    L.class_metrics = {"bench": bench, "ratio_pct": dec["ratio_pct"], "facts": dec["facts"], "needs": dec["needs"]}
    if dec["cls"]:
        reason = ""
        explain_fn = explain
        if explain_fn is None:
            from ..config import env
            explain_fn = _gemini_explain if env().has_gemini else None
        if explain_fn is not None:
            try:
                reason = explain_fn(_explain_prompt(lv, dec), str(s["gemini.model"]))
            except Exception:  # noqa: BLE001 - the rule text below is always a complete answer
                reason = ""
        L.class_reason = reason or ". ".join(dec["facts"]) + "."
    else:
        L.class_reason = dec["needs"] or "Not enough information to classify"
    return L.lead_class
