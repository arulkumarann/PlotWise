"""Excel 2 for all leads: every lead whose EC analysis has results, with its nearby layouts, in one file."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..db import session_scope
from ..models import Analysis, ECEntry, Layout, Lead
from ..settings_schema import effective
from .excel_export import build_final
from . import lead_class, lead_fields, lead_text
from .leads_excel import FILL

_ORDER = {"good": 0, "mid": 1, "avg": 2, "bad": 3}


def analysed(db: Session) -> list[tuple[Lead, Analysis, list[Layout]]]:
    """Best class first, newest first inside a class. A lead is in as soon as its EC step has produced something."""
    leads = db.query(Lead).filter(Lead.analysis_id != "", Lead.archived.is_(False)).order_by(Lead.last_msg_at.desc()).all()
    out, seen = [], set()
    for L in sorted(leads, key=lambda x: _ORDER.get(x.lead_class, 4)):
        a = db.get(Analysis, L.analysis_id) if L.analysis_id not in seen else None
        if a is None:
            continue
        seen.add(a.id)
        lays = db.query(Layout).filter_by(analysis_id=a.id).order_by(Layout.sort).all()
        if any(l.enabled and l.metrics for l in lays):
            out.append((L, a, lays))
    return out


def label(i: int, L: Lead) -> str:
    """The band above a lead's layouts: the land, who sent it, how much, and the class."""
    bench = (L.class_metrics or {}).get("bench") or {}
    place = " ".join((L.land_details or "").split())
    size = lead_fields.tidy_extent(L.land_extent or "")
    bits = [lead_text.title(L), size if len(size) <= 40 else "", L.mediator_name, L.mobile, place[:90] + ("..." if len(place) > 90 else "")]
    if L.deal_type != "JV" and L.ask_per_sqft:
        bits.append(f"asks INR {round(L.ask_per_sqft):,} per sqft")
    if bench.get("market_ppsf"):
        bits.append(f"plots nearby INR {round(bench['market_ppsf']):,} per sqft")
    p = (L.class_metrics or {}).get("profit")
    if p:
        bits.append(f"total cost INR {p['total_cost']:,} per sqft of plot")
        bits.append(f"{p['pct']:g}% profit" if p["pct"] >= 0 else f"{-p['pct']:g}% loss")
    speed = (L.class_metrics or {}).get("pace") or {}
    if speed.get("months"):
        bits.append(f"{speed['plots']:,} plots, about {speed['months']} months to sell")
    bits.append(lead_class.label(L))
    return f"{i}. " + " | ".join(b for b in bits if b)


def build() -> bytes:
    with session_scope() as db:
        groups, sales = [], {}
        for i, (L, a, lays) in enumerate(analysed(db), 1):
            groups.append({"label": label(i, L), "short": f"{i}. {lead_text.title(L)}", "lat": a.subject_lat, "lon": a.subject_lon, "fill": FILL.get(L.lead_class, FILL[""]), "layouts": lays,
                           "pace": (L.class_metrics or {}).get("pace")})
            for e in db.query(ECEntry).filter_by(analysis_id=a.id, is_first_sale=True).all():
                sales.setdefault(e.layout_id, []).append(e)
        return build_final(groups, sales, effective(db))
