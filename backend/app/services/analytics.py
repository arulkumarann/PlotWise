"""Classification of first sales and quarterly absorption / price metrics (pure functions)."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from typing import Any, Iterable

from .tamil import name_key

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


# ------------------------------------------------------------------ classification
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


def developer_keys(candidates: list[Any]) -> set[str]:
    """People who appear as sellers in a large share of the plot sales are the developer."""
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
        threshold = 1
    return {k for k, n in support.items() if n >= threshold and len(k) >= 3}


def classify_first_sales(entries: list[Any], s: dict[str, Any]) -> int:
    """Set e.is_first_sale for every non-overridden entry. Returns the number of first sales."""
    cands = [e for e in entries if is_candidate(e, s)]
    rule = s.get("analysis.first_sale_rule", "developer")
    dev = developer_keys(cands) if rule == "developer" else set()
    count = 0
    for e in entries:
        if getattr(e, "overridden", False):
            count += 1 if e.is_first_sale else 0
            continue
        ok = False
        if e in cands:
            if rule == "all":
                ok = True
            else:
                keys = [name_key(n) for n in (e.executants or [])]
                ok = any(d in k for d in dev for k in keys)
        e.is_first_sale = ok
        count += 1 if ok else 0
    return count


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


def drop_other_phases(entries: list[Any], project_name: str) -> int:
    """Phases of one development often share a survey number, so one EC carries all of them: a deed that names another phase is not a
    sale of this layout. A person's own tick is never changed. Returns how many were left out."""
    mine, n = phase_of(project_name), 0
    if mine is None:
        return 0
    for e in entries:
        other = phase_of(getattr(e, "layout_name", "") or "")
        if e.is_first_sale and not getattr(e, "overridden", False) and other is not None and other != mine:
            e.is_first_sale = False
            n += 1
    return n


def fill_prices(entries: Iterable[Any], s: dict[str, Any]) -> None:
    basis = str(s.get("analysis.price_basis", "consideration"))
    for e in entries:
        p = _price(e, basis)
        e.price_per_sqft = round(p / e.area_sqft, 2) if p and e.area_sqft and e.area_sqft > 0 else None


# ------------------------------------------------------------------ metrics
def _round_to(v: float, step: int) -> int:
    return int(round(v / step) * step)


def compute_metrics(entries: list[Any], s: dict[str, Any]) -> dict[str, Any]:
    basis = str(s.get("excel.quarter_basis", "calendar"))
    price_basis = str(s.get("analysis.price_basis", "consideration"))
    sold = [e for e in entries if e.is_first_sale and e.reg_date]
    units: dict[str, int] = defaultdict(int)
    val: dict[str, float] = defaultdict(float)
    area: dict[str, float] = defaultdict(float)
    for e in sold:
        k = qkey(*quarter_of(e.reg_date, basis))
        units[k] += max(1, len(e.plot_nos or []))
        p = _price(e, price_basis)
        if p and e.area_sqft and e.area_sqft > 0:
            val[k] += p
            area[k] += e.area_sqft
    ppsf = {k: round(val[k] / area[k], 2) for k in area if area[k] > 0}
    sizes = [e.area_sqft for e in sold if e.area_sqft]
    dates = sorted(e.reg_date for e in sold)
    quarters = sorted(units)
    early = [e for e in sorted(sold, key=lambda x: x.reg_date) if _price(e, price_basis) and e.area_sqft and e.area_sqft > 0][:3]
    launch_bsp = None
    if early:  # robust against one odd first deed: price of the first three deeds, area-weighted
        launch_bsp = _round_to(sum(_price(e, price_basis) for e in early) / sum(e.area_sqft for e in early), 10)
    recent = [ppsf[q] for q in sorted(ppsf)[-2:]]
    current = ""
    if recent:
        lo, hi = _round_to(min(recent), 50), _round_to(max(recent), 50)
        current = str(lo) if lo == hi else f"{lo}-{hi}"
    total_units = sum(units.values())
    tot_val = sum(val.values())
    tot_area = sum(area.values())
    return {
        "units": dict(units),
        "ppsf": ppsf,
        "total_sold": total_units,
        "sold_deeds": len(sold),
        "first_sale": dates[0].isoformat() if dates else None,
        "last_sale": dates[-1].isoformat() if dates else None,
        "avg_ppsf": round(tot_val / tot_area, 2) if tot_area else None,
        "min_size": round(min(sizes)) if sizes else None,
        "max_size": round(max(sizes)) if sizes else None,
        "avg_size": round(sum(sizes) / len(sizes)) if sizes else None,
        "size_range": f"{round(min(sizes))} - {round(max(sizes))}" if sizes else "",
        "launch_bsp": launch_bsp,
        "current_bsp": current,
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
    put("launch_bsp", m.get("launch_bsp"))
    put("current_bsp", m.get("current_bsp"))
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
