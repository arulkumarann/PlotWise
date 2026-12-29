"""Best / Economical / Average / Not feasible for a lead, by the client's (Subham's) profit rule.

The class is decided by fixed rules (all numbers live in Settings), so the same lead always gets the same class. Gemini only writes
the one-line reason afterwards and can never change the class.

  Outright land (OR), everything per sqft of plot we can sell:
    land cost     = asking price per acre / saleable sqft per acre (26,000)
    total cost    = land cost + development cost (500, everything included)
    selling price = nearby plot price
    profit        = (selling price - total cost) / total cost
    50% or more = Best, 30% = Economical, 20% = Average, below that = Not feasible.
    Example: 2 Cr per acre -> 769 + 500 = 1,269 -> sells at 1,904 for 50%.
  Joint venture (JV): the client has not given a profit rule for it, so the older share rule stays:
    landowner share x saleable share of the land, against two limits.
  The selling speed of the nearby layouts (pace.py) turns the profit into profit per month. It is shown and mentioned, not part of the class.
  Then, if switched on: slow nearby sales and a narrow road each lower the class one step.

  website price      = the middle asking price of plots advertised around the land, plus the nearby layouts' own advertised prices
  registered price   = per nearby layout, the average price per sqft in its sale deeds (latest quarters with sales, only layouts that
                       sold recently); then the middle value across those layouts. Usually close to the government guideline value.
  nearby plot price  = the website price, or the registered price when too few adverts are found (Settings can change this)

The keys stored in the database are older than the names shown: good = Best, mid = Economical, avg = Average, bad = Not feasible.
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
from . import pace
from .websearch import plain_name
from .analytics import from_qindex, qindex, qkey, quarter_of

ORDER = ["bad", "avg", "mid", "good"]
LABEL = {"good": "Best", "mid": "Economical", "avg": "Average", "bad": "Not feasible", "": "Not classified"}
RULE = "profit-2"  # stored with every class; a lead classed under an older rule is worked out again when the server starts
ACRE = 43560.0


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
    sold_n = sum((l.metrics or {}).get("total_sold") or 0 for l in peers if (l.metrics or {}).get("sold_sqft"))
    sold_sqft = sum((l.metrics or {}).get("sold_sqft") or 0 for l in peers)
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
        "monthly": pace.nearby(peers, today, int(s["leads.pace_months"])),
        "plot_sqft": round(sold_sqft / sold_n) if sold_n else None,  # the usual plot size nearby, from the sale deeds
        "rows": rows,
    }


def saleable_share(s: dict[str, Any]) -> float:
    """The part of a land that can be sold as plots, 0..1 (26,000 of an acre's 43,560 sqft)."""
    return float(s["leads.saleable_per_acre"]) / ACRE


def profit(ask_per_sqft: float, plot_price: float, s: dict[str, Any]) -> dict[str, Any]:
    """The client's sum for an outright land. All prices are per sqft of plot, except the land prices per acre."""
    per_acre, dev = float(s["leads.saleable_per_acre"]), float(s["leads.dev_cost"])
    sell = plot_price * float(s["leads.sell_pct"]) / 100.0
    land = ask_per_sqft * ACRE / per_acre
    cost = land + dev
    levels = [("good", float(s["leads.profit_best"])), ("mid", float(s["leads.profit_economical"])), ("avg", float(s["leads.profit_average"]))]
    pct = round((sell / cost - 1) * 100, 1)
    return {
        "pct": pct, "cls": next((c for c, least in levels if pct >= least), "bad"),
        "land_cost": round(land), "dev_cost": round(dev), "total_cost": round(cost), "sell": round(sell),
        "ask_per_acre": round(ask_per_sqft * ACRE), "saleable_per_acre": round(per_acre),
        # the highest land price that still gives each level its profit (None: not possible at this selling price)
        "levels": [{"cls": c, "label": LABEL[c], "profit": least, "sell_at": round(cost * (1 + least / 100)),
                    "max_per_acre": round(m) if (m := (sell / (1 + least / 100) - dev) * per_acre) > 0 else None} for c, least in levels],
    }


def _pace(lead: dict[str, Any], bench: dict[str, Any], s: dict[str, Any], p: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """How many plots this land gives and how long they take to sell at the nearby speed. Shown only; it does not change the class."""
    size, extent = bench.get("plot_sqft"), lead.get("extent_sqft")
    if not size or not extent:
        return None
    plots = max(1, round(extent * saleable_share(s) / size))
    m = bench.get("monthly") or {}
    return {"plots": plots, "plot_sqft": size, "sold_nearby": int(bench.get("units_recent", 0)), "quarters": bench.get("window_quarters"),
            "unfinished": bench.get("unfinished") or 0, "layouts": m.get("layouts", 0), "no_sales": m.get("no_sales", 0), "unsure": m.get("unsure", 0),
            "history": m.get("months") or [],
            **pace.for_land(plots, m, p["pct"] if p else None, p["sell"] if p else None, int(s["leads.sell_within_months"]))}


def _down(c: str) -> str:
    return ORDER[max(0, ORDER.index(c) - 1)]


def rule(lead: dict[str, Any], bench: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
    """The decision. Returns {cls, profit, ratio_pct (JV only), pace, summary, facts[], needs}. cls is '' when it cannot be decided,
    and `needs` says what is missing."""
    facts: list[str] = []
    out: dict[str, Any] = {"cls": "", "ratio_pct": None, "profit": None, "pace": _pace(lead, bench, s), "summary": "", "facts": facts, "needs": ""}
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
        ratio = share * saleable_share(s)
        implied = mp * ratio / 100.0
        good, mid = float(s["leads.good_max_pct"]), float(s["leads.mid_max_pct"])
        cls = "good" if ratio <= good else "mid" if ratio <= mid else "bad"
        out["ratio_pct"] = round(ratio, 1)
        facts.append(f"JV: landowner share {share:g}% of about {saleable_share(s) * 100:.0f}% saleable land = about Rs {implied:,.0f} per sqft of land, {ratio:.0f}% of the plot price")
        facts.append(f"{ratio:.0f}% against the JV limits of {good:g}% and {mid:g}% gives {LABEL[cls]}. This is the older share rule: there is no profit rule for JV yet")
        out["summary"] = f"JV: the landowner's {share:g}% share works out to {ratio:.0f}% of the nearby plot price (older share rule, no profit rule for JV yet)"
    else:
        ask = lead.get("ask_per_sqft")
        if not ask:
            out["needs"] = "No asking price per sqft: add the price (or the extent for a total price)"
            return out
        p = out["profit"] = profit(ask, mp, s)
        out["pace"] = _pace(lead, bench, s, p)
        cls = p["cls"]
        gain = f"{p['pct']:g}% profit" if p["pct"] >= 0 else f"a loss of {-p['pct']:g}%"
        facts.append(f"Land at Rs {p['ask_per_acre'] / 1e7:.2f} Cr per acre / {p['saleable_per_acre']:,} saleable sqft = Rs {p['land_cost']:,} per sqft of plot. "
                     f"With Rs {p['dev_cost']:,} development the total cost is Rs {p['total_cost']:,}")
        if p["sell"] != round(mp):
            facts.append(f"Selling price: {float(s['leads.sell_pct']):g}% of the nearby plot price = Rs {p['sell']:,}")
        facts.append(f"Selling at Rs {p['sell']:,} gives {gain}: {LABEL[cls]} ("
                     + ", ".join(f"{x['label']} from {x['profit']:g}%" for x in p["levels"]) + ")")
        out["summary"] = f"Total cost Rs {p['total_cost']:,} per sqft of plot, plots nearby sell at about Rs {p['sell']:,}: {gain}"
    if s["leads.slow_check"]:
        need, got = int(s["leads.slow_min_units"]), int(bench.get("units_recent", 0))
        if got < need and bench.get("unfinished"):
            facts.append(f"Sales pace not judged: {bench['unfinished']} EC search(es) did not finish, so the count so far ({got} sold) may be too low")
        elif got < need:
            lowered = _down(cls)
            facts.append(f"Slow nearby sales: {got} plots sold in the last {bench.get('window_quarters')} quarters, fewer than {need}"
                         + (f", so lowered to {LABEL[lowered]}" if lowered != cls else ""))
            if lowered != cls:
                out["summary"] += f". Lowered to {LABEL[lowered]} because only {got} plot{'' if got == 1 else 's'} sold nearby in {bench.get('window_quarters')} quarters"
            cls = lowered
        else:
            facts.append(f"Nearby sales are healthy: {got} plots in the last {bench.get('window_quarters')} quarters")
    if s["leads.road_check"]:
        ft = F.road_feet(lead.get("road_width") or "")
        mn = float(s["leads.min_road_ft"])
        if ft is not None and ft < mn:
            lowered = _down(cls)
            facts.append(f"Narrow road: {ft:g} ft, below {mn:g} ft" + (f", so lowered to {LABEL[lowered]}" if lowered != cls else ""))
            if lowered != cls:
                out["summary"] += f". Lowered to {LABEL[lowered]} because the road is only {ft:g} ft"
            cls = lowered
    if out["pace"]:
        said = pace.sentence(out["pace"])
        if said:
            facts.append(f"{said} (average of {out['pace']['layouts']} layouts, first {bench['monthly']['window']} months after registration)")
            out["summary"] += f". {said}"
        else:
            facts.append(f"This land gives about {out['pace']['plots']:,} plots of {out['pace']['plot_sqft']:,} sqft; nearby layouts sold "
                         f"{out['pace']['sold_nearby']:,} in the last {out['pace']['quarters']} quarters")
    out["cls"] = cls
    return out


def _explain_prompt(lead: dict[str, Any], decision: dict[str, Any]) -> str:
    return ("Write ONE or TWO short plain sentences (max 45 words) telling a land buyer why this land lead was classed "
            f"{LABEL[decision['cls']]}, and how soon its plots would sell if the facts say so. Use only these facts, no new numbers, do not change the class.\n"
            f"Lead: {lead.get('land_details', '')[:200]} ({lead.get('land_extent', '')}).\n- " + "\n- ".join(decision["facts"]))


def _gemini_explain(prompt: str, model: str) -> str:
    from . import gemini

    text, _ = gemini._generate(prompt, model, search=False, json_mode=False, temperature=0.2)
    return " ".join(text.split()).strip('"')[:300]


def lead_values(L: Lead) -> dict[str, Any]:
    return {"deal_type": L.deal_type, "ask_per_sqft": L.ask_per_sqft, "landowner_share_pct": L.landowner_share_pct,
            "extent_sqft": L.extent_sqft, "road_width": L.road_width, "land_details": L.land_details, "land_extent": L.land_extent}


def classify_lead(db: Session, L: Lead, explain: Callable[[str, str], str] | None = None, today: date | None = None, force: bool = False) -> str:
    """Work out and store the class from the lead's analysis. A class set by hand is kept unless force=True; only its numbers are renewed."""
    by_hand = L.class_by == "manual" and not force
    s = effective(db)
    a = db.get(Analysis, L.analysis_id) if L.analysis_id else None
    if a is None:
        if by_hand:
            return L.lead_class
        L.lead_class, L.class_by, L.class_reason = "", "", "No EC analysis yet"
        L.class_metrics = {}
        return ""
    lays = db.query(Layout).filter_by(analysis_id=a.id).all()
    unfinished = db.query(ECTask).filter(ECTask.analysis_id == a.id, ECTask.status.in_(("failed", "skipped", "pending"))).count()
    bench = benchmark(lays, s, today, a.area_price, unfinished)
    lv = lead_values(L)
    dec = rule(lv, bench, s)
    L.class_metrics = {"rule": RULE, "bench": bench, **{k: dec[k] for k in ("profit", "ratio_pct", "pace", "facts", "needs")}}
    if by_hand:
        return L.lead_class
    L.lead_class, L.class_by, L.classified_at = dec["cls"], "auto", now()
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
        L.class_reason = reason or dec["summary"] + "."
    else:
        L.class_reason = dec["needs"] or "Not enough information to classify"
    return L.lead_class


def recheck(db: Session, outdated_only: bool = False) -> int:
    """Work out the class of every analysed lead again (after a rule or a number in Settings changed). A class set by hand is kept.
    No Gemini call: the reason is the rule's own sentence. Returns how many classes were worked out."""
    n = 0
    for L in db.query(Lead).filter(Lead.analysis_id != "", Lead.ec_status == "review").all():
        if L.classified_at is None or (outdated_only and (L.class_metrics or {}).get("rule") == RULE):
            continue  # not classed yet: the background loop does it
        classify_lead(db, L, explain=lambda _p, _m: "")
        n += L.class_by != "manual"
    db.commit()
    return n
