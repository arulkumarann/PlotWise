"""Classification of first sales and quarterly absorption / price metrics (pure functions)."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from typing import Any, Iterable

from .deed_names import name_match, same_person
from .tamil import name_key
from .tnrera import full_numbers

# ------------------------------------------------------------------ quarters
def quarter_of(d: date, basis: str = "calendar") -> tuple[int, int]:
    """Return (year, quarter). Fiscal = April..March, labelled by the fiscal year's ending year."""
    if basis == "fiscal":
        fy = d.year + 1 if d.month >= 4 else d.year
        q = ((d.month - 4) % 12) // 3 + 1
        return fy, q
    return d.year, (d.month - 1) // 3 + 1


def qlabel(y: int, q: int) -> str:
    return f"Q{q}-{y}"


def qkey(y: int, q: int) -> str:  # sortable
    return f"{y}-Q{q}"


def parse_qlabel(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*Q([1-4])[-\s]*(\d{4})\*?\s*", s or "")
    if not m:
        raise ValueError(f"bad quarter label: {s!r}")
    return int(m.group(2)), int(m.group(1))


def qindex(y: int, q: int) -> int:
    return y * 4 + (q - 1)


def from_qindex(i: int) -> tuple[int, int]:
    return i // 4, i % 4 + 1


def quarter_range(start: tuple[int, int], end: tuple[int, int]) -> list[tuple[int, int]]:
    return [from_qindex(i) for i in range(qindex(*start), qindex(*end) + 1)]


# ------------------------------------------------------------------ months
def month_key(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def month_index(k: str) -> int:
    return int(k[:4]) * 12 + int(k[5:7]) - 1


def month_from(i: int) -> str:
    return f"{i // 12}-{i % 12 + 1:02d}"


# ------------------------------------------------------------------ classification
COUNT_VERSION = 4  # how an EC is read into a layout; layouts done the older way are done again when the server starts


def _price(e: Any, basis: str) -> float | None:
    c, m = getattr(e, "consideration", None), getattr(e, "market_value", None)
    if basis == "market_value":
        return m or c
    if basis == "higher":
        vals = [v for v in (c, m) if v]
        return max(vals) if vals else None
    return c or m


def is_candidate(e: Any, s: dict[str, Any]) -> bool:
    kws = [k.strip() for k in str(s.get("analysis.sale_keyword", "sale, conveyance")).lower().split(",") if k.strip()]
    nature = (getattr(e, "nature", "") or "").lower()
    if kws and not any(k in nature for k in kws):  # the portal calls older sales "Conveyance Non Metro/UA"
        return False
    if s.get("analysis.plot_only", True) and "plot" not in (getattr(e, "property_type", "") or "").lower():
        return False
    p = _price(e, str(s.get("analysis.price_basis", "consideration")))
    if not p or p < float(s.get("analysis.min_price", 0) or 0):
        return False
    return getattr(e, "reg_date", None) is not None


def developer_keys(candidates: list[Any], least: int = 1) -> set[str]:
    """People who appear as sellers in a large share of the plot sales are the developer. `least` = sales needed for that."""
    if not candidates:
        return set()
    docs_keys = [[name_key(n) for n in (e.executants or []) if n] for e in candidates]
    counter: Counter[str] = Counter()
    for keys in docs_keys:
        for k in set(keys):
            counter[k] += 1
    # a key also counts for docs where it is contained in a longer joined executant string
    all_keys = list(counter)
    support: dict[str, int] = {}
    for k in all_keys:
        support[k] = sum(1 for keys in docs_keys if any(k in other for other in keys))
    threshold = max(2, round(0.4 * len(candidates)))
    if len(candidates) < 3:
        threshold = least
    return {k for k, n in support.items() if n >= threshold and len(k) >= 3}


def plot_key(p: str) -> str:
    """'112 A' and '112A' are one plot, and so is '9 EASTERN PART' of plot 9."""
    t = re.sub(r"\b(?:EASTERN|WESTERN|NORTHERN|SOUTHERN|EAST|WEST|NORTH|SOUTH|PART|PORTION|SIDE|HALF|PLOTS?|NOS?)\b", " ", str(p).upper())
    t = re.sub(r"[^0-9A-Z]+", "", t)
    return re.sub(r"^0+(?=\d)", "", t)


def own_land(surveys: Iterable[str]) -> list[str]:
    """The registration's survey numbers in full: ['96/3A', '5A', '112'] -> ['96/3A', '96/5A', '112']."""
    return full_numbers(str(t) for t in surveys or [])[0]


def on_own_land(extent: str, land: list[str]) -> bool:
    """Is the plot in this deed cut from one of the registration's survey numbers? 96/3A7 is part of 96/3A, but 1/16 is not part of 1/1."""
    for d in re.findall(r"\d+/[0-9A-Z]+", (extent or "").upper()):
        for r in land:
            if d == r or ("/" not in r and d.split("/")[0] == r):
                return True
            if "/" in r and d.startswith(r) and not (r[-1].isdigit() and d[len(r)].isdigit()):
                return True
    return False


def new_plots(entries: Iterable[Any]) -> dict[int, int]:
    """id(entry) -> how many plots it sells that no earlier counted deed sold. A deed without a plot number counts as one."""
    seen: set[str] = set()
    out: dict[int, int] = {}
    for e in sorted((x for x in entries if x.is_first_sale and x.reg_date), key=lambda x: (x.reg_date, x.serial or 0)):
        keys = {k for p in (e.plot_nos or []) if (k := plot_key(p))}
        out[id(e)] = len(keys - seen) if keys else 1
        seen |= keys
    return out


def classify_first_sales(entries: list[Any], s: dict[str, Any], project: str = "", promoter: str = "", since: date | None = None,
                         plots: int | None = None, surveys: Iterable[str] = ()) -> dict[str, Any]:
    """Set e.is_first_sale for every entry a person has not ticked or unticked. One EC covers whole survey numbers, so it also lists the
    land's older sales and other layouts on the same numbers. A deed is a sale of this layout when

      1. it is registered on or after the layout's own registration (`since`): plots cannot be sold before it;
      2. the layout named in the deed, if any, is not another one;
      3. one thing ties it to this layout: it names it, the seller is the registered promoter, or the plot is cut from the survey
         numbers in the registration (`surveys`) and its number fits (many deeds leave the name out). Other deeds by those same
         sellers count too. When nothing at all is tied to it, whoever sells most of the plots is taken as the developer (one
         sale is not enough for that: it may be any house on the same survey number);
      4. its plot was not sold before (a plot sold again is a resale).

    If that still finds more plots than were registered, only deeds that name the layout or its promoter count. Returns
    {sold, before, other_layout, resale, strict, over}: over = even then there are too many, so the count cannot be right."""
    info = {"sold": 0, "before": 0, "other_layout": 0, "resale": 0, "strict": False, "over": False}
    rule = s.get("analysis.first_sale_rule", "developer")
    land = own_land(surveys)
    fixed = [e for e in entries if getattr(e, "overridden", False)]
    for e in entries:
        if e not in fixed:
            e.is_first_sale = False
    pool = []
    for e in (x for x in entries if x not in fixed and is_candidate(x, s)):
        if since and e.reg_date < since:
            info["before"] += 1
            continue
        named = name_match(getattr(e, "layout_name", "") or "", project) if project else None
        if named is not False and s.get("analysis.same_phase_only", True) and project:
            theirs, ours = phase_of(getattr(e, "layout_name", "") or ""), phase_of(project)
            if None not in (theirs, ours) and theirs != ours:
                named = False
        if named is False and rule != "all":
            info["other_layout"] += 1
            continue
        nos = [int(m.group(0)) for p in (e.plot_nos or []) if (m := re.match(r"\d+", plot_key(p)))]
        named = bool(named) or (bool(nos) and on_own_land(getattr(e, "survey_extent", "") or "", land) and max(nos) <= (plots or 10**6))
        pool.append((e, named, bool(promoter) and any(same_person(x, promoter) for x in (e.executants or []))))
    own = [e for e, named, prom in pool if named or prom]
    dev = set() if rule != "developer" else developer_keys(own) if own else developer_keys([e for e, _, _ in pool], least=2)

    def count(strict: bool) -> int:
        for e in entries:
            if e not in fixed:
                e.is_first_sale = False
        buyers: set[str] = set()
        info["resale"] = 0
        for e, named, prom in sorted(pool, key=lambda x: (x[0].reg_date, x[0].serial or 0)):
            keys = [name_key(n) for n in (e.executants or [])]
            seller = any(d in k for d in dev for k in keys)
            ok = rule == "all" or named or prom or (seller and not strict)
            if ok and rule != "all" and not (seller or prom) and any(k in buyers for k in keys):
                ok = False  # someone who bought here sells it on
                info["resale"] += 1
            if ok:
                e.is_first_sale = True
                buyers |= {name_key(n) for n in (e.claimants or []) if n}
        if rule != "all":
            fresh = new_plots(entries)
            for e in (x for x, _, _ in pool if x.is_first_sale):
                if fresh.get(id(e)) == 0:
                    e.is_first_sale = False
                    info["resale"] += 1
        return sum(new_plots(entries).values())

    n = count(False)
    if plots and n > plots and rule == "developer" and own:
        n, info["strict"] = count(True), True
    info["sold"] = sum(1 for e in entries if e.is_first_sale)
    info["over"] = bool(plots and n > plots)
    return info


def belongs(entries: Iterable[Any], s: dict[str, Any], project: str = "", promoter: str = "", plots: int | None = None, surveys: Iterable[str] = ()) -> dict[str, str]:
    """{entry id: why it belongs to this layout}. An EC covers whole survey numbers, so it also lists houses, flats and other layouts there.
    Any kind of deed can belong to the layout, not only its plot sales: a loan on one of its plots, or how its land was bought."""
    land = own_land(surveys)
    out: dict[str, str] = {}
    for e in entries:
        name = getattr(e, "layout_name", "") or ""
        named = name_match(name, project) if project else None
        if named is not False and s.get("analysis.same_phase_only", True) and project:
            theirs, ours = phase_of(name), phase_of(project)
            if None not in (theirs, ours) and theirs != ours:
                named = False
        nos = [int(m.group(0)) for p in (e.plot_nos or []) if (m := re.match(r"\d+", plot_key(p)))]
        if e.is_first_sale:
            out[e.id] = "counted"
        elif named:
            out[e.id] = "name"
        elif named is False:
            continue
        elif promoter and any(same_person(x, promoter) for x in [*(e.executants or []), *(e.claimants or [])]):
            out[e.id] = "promoter"
        elif on_own_land(getattr(e, "survey_extent", "") or "", land) and not (nos and plots and max(nos) > plots):
            out[e.id] = "survey"
    return out


_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50}
_PHASE = re.compile(r"\b(?:phase|ph)\b[\s.:\-\u2013]*([ivxl]{1,7}|\d{1,3})\b", re.I)


def phase_of(name: str) -> int | None:
    """'... EXTENSION, PHASE IX' -> 9, 'Phase 2' -> 2, no phase named -> None."""
    m = None
    for m in _PHASE.finditer(name or ""):
        pass
    if m is None:
        return None
    t = m.group(1).lower()
    if t.isdigit():
        return int(t)
    vals = [_ROMAN[c] for c in t]
    return sum(-v if i + 1 < len(vals) and v < vals[i + 1] else v for i, v in enumerate(vals))


def fill_prices(entries: Iterable[Any], s: dict[str, Any]) -> None:
    basis = str(s.get("analysis.price_basis", "consideration"))
    for e in entries:
        p = _price(e, basis)
        e.price_per_sqft = round(p / e.area_sqft, 2) if p and e.area_sqft and e.area_sqft > 0 else None


# ------------------------------------------------------------------ metrics
def compute_metrics(entries: list[Any], s: dict[str, Any]) -> dict[str, Any]:
    basis = str(s.get("excel.quarter_basis", "calendar"))
    price_basis = str(s.get("analysis.price_basis", "consideration"))
    sold = [e for e in entries if e.is_first_sale and e.reg_date]
    units: dict[str, int] = defaultdict(int)  # by quarter
    val: dict[str, float] = defaultdict(float)
    area: dict[str, float] = defaultdict(float)
    m_units: dict[str, int] = defaultdict(int)  # the same by month
    m_val: dict[str, float] = defaultdict(float)
    m_area: dict[str, float] = defaultdict(float)
    fresh = new_plots(sold)
    for e in sold:
        k, mk = qkey(*quarter_of(e.reg_date, basis)), month_key(e.reg_date)
        n = max(1, fresh.get(id(e), 1))
        units[k] += n
        m_units[mk] += n
        p = _price(e, price_basis)
        if p and e.area_sqft and e.area_sqft > 0:
            val[k] += p
            area[k] += e.area_sqft
            m_val[mk] += p
            m_area[mk] += e.area_sqft
    ppsf = {k: round(val[k] / area[k], 2) for k in area if area[k] > 0}
    sizes = [e.area_sqft for e in sold if e.area_sqft]
    dates = sorted(e.reg_date for e in sold)
    total_units = sum(units.values())
    tot_val = sum(val.values())
    tot_area = sum(area.values())
    return {
        "v": COUNT_VERSION,
        "units": dict(units),
        "ppsf": ppsf,
        "months": dict(m_units),
        "month_ppsf": {k: round(m_val[k] / m_area[k], 2) for k in m_area if m_area[k] > 0},
        "total_sold": total_units,
        "sold_deeds": len(sold),
        "first_sale": dates[0].isoformat() if dates else None,
        "last_sale": dates[-1].isoformat() if dates else None,
        "avg_ppsf": round(tot_val / tot_area, 2) if tot_area else None,
        "min_size": round(min(sizes)) if sizes else None,
        "max_size": round(max(sizes)) if sizes else None,
        "avg_size": round(sum(sizes) / len(sizes)) if sizes else None,
        "size_range": f"{round(min(sizes))} - {round(max(sizes))}" if sizes else "",
        "total_value": round(tot_val) if tot_val else 0,
        "sold_sqft": round(tot_area) if tot_area else 0,
    }


def apply_metrics(layout: Any, m: dict[str, Any]) -> None:
    """Fill derived layout columns unless the user (or a source) has set them."""
    prov = dict(layout.provenance or {})

    def can_set(field: str) -> bool:
        src = (prov.get(field) or {}).get("source")
        return src in (None, "", "derived")

    def put(field: str, value: Any) -> None:
        if value in (None, "") or not can_set(field):
            return
        setattr(layout, field, value)
        prov[field] = {"source": "derived", "confidence": 0.7}

    first = m.get("first_sale")
    if first and can_set("launch_date") and layout.launch_date is None:
        y, mo, _ = (int(x) for x in first.split("-"))
        put("launch_date", date(y, mo, 1))
    put("unit_size_range", m.get("size_range"))
    for field, empty in (("launch_bsp", None), ("current_bsp", "")):  # a deed's price is not a selling price: one taken from an EC earlier goes
        if (prov.get(field) or {}).get("source") == "derived":
            setattr(layout, field, empty)
            prov.pop(field)
    sold = m.get("total_sold") or 0
    if m.get("no_data"):
        for field in ("unsold_units", "absorbed_pct"):  # an earlier run may have derived them from nothing
            if (prov.get(field) or {}).get("source") == "derived":
                setattr(layout, field, None)
                prov.pop(field)
    elif layout.launched_units:
        if can_set("unsold_units"):
            put("unsold_units", max(0, layout.launched_units - sold))
        if can_set("absorbed_pct"):
            put("absorbed_pct", round(min(100.0, sold * 100.0 / layout.launched_units), 2))
        if m.get("avg_size") and can_set("launched_sqft") and not layout.launched_sqft:
            put("launched_sqft", float(layout.launched_units * m["avg_size"]))
    layout.provenance = prov
    layout.metrics = m
