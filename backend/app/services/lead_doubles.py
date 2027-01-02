"""The same land sent by two people. Brokers pass lands on to each other, so one land can arrive from several numbers, each time as a lead of
its own. They are marked, never merged: who brings it, and at what price, can differ. Worked out from the leads each time, nothing is stored.
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Any, Iterable

SAME_SPOT_KM = 0.15
NEAR_KM = 1.0  # two people rarely drop the pin on the same corner of a large land
SPOT_SIZE = 0.05  # at the same spot the sizes may differ this much (10.2 acres, 10 acres)
SAME_SIZE = 0.02
SAME_WORDS = 0.7


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[\W_]+", " ", (s or "").lower()).split())


def _km(a: Any, b: Any) -> float | None:
    from .tnrera import haversine_km
    return haversine_km(a.lat, a.lon, b.lat, b.lon) if None not in (a.lat, a.lon, b.lat, b.lon) else None


def _sizes(a: Any, b: Any) -> float | None:
    """How far apart the two sizes are (0.02 = 2%), or None when one is not known."""
    x, y = a.extent_sqft, b.extent_sqft
    return abs(x - y) / max(x, y) if x and y else None


def same_land(a: Any, b: Any) -> bool:
    """Two leads of different senders that are about one land: the same spot and no different size, or the same size in the same words."""
    if a.contact == b.contact:
        return False
    km, off = _km(a, b), _sizes(a, b)
    if km is not None and km <= SAME_SPOT_KM:
        return off is None or off <= SPOT_SIZE
    if off is None or off > SAME_SIZE or (km is not None and km > NEAR_KM):
        return False
    x, y = _norm(a.land_details), _norm(b.land_details)
    words = SequenceMatcher(None, x, y)
    return min(len(x), len(y)) >= 8 and words.real_quick_ratio() >= SAME_WORDS and words.quick_ratio() >= SAME_WORDS and words.ratio() >= SAME_WORDS  # the quick ones rule most out


def find(leads: Iterable[Any]) -> dict[str, list[Any]]:
    """Lead id -> the leads of other senders about the same land. Only leads at the same spot or of the same size are compared."""
    leads = [L for L in leads if not L.archived]
    groups: dict[tuple, list[Any]] = defaultdict(list)
    for L in leads:
        if L.lat is not None and L.lon is not None:
            y, x = int(L.lat // 0.002), int(L.lon // 0.002)  # squares of about 220 m; a land near an edge has its neighbour next door
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    groups[("spot", y + dy, x + dx)].append(L)
    out: dict[str, dict[str, Any]] = defaultdict(dict)

    def compare(a: Any, b: Any) -> None:
        if a.id != b.id and b.id not in out[a.id] and same_land(a, b):
            out[a.id][b.id], out[b.id][a.id] = b, a

    for near in groups.values():
        for i, a in enumerate(near):
            for b in near[i + 1:]:
                compare(a, b)
    sized = sorted((L for L in leads if L.extent_sqft), key=lambda L: L.extent_sqft)
    for i, a in enumerate(sized):
        for b in sized[i + 1:]:
            if b.extent_sqft * (1 - SAME_SIZE) > a.extent_sqft:
                break
            compare(a, b)
    return {k: sorted(v.values(), key=lambda L: L.created_at) for k, v in out.items() if v}


def of_all(db: Any) -> dict[str, list[Any]]:
    """The same for every lead in the database; only the columns this needs are read, because the lead list asks for it every few seconds."""
    from ..models import Lead
    return find(db.query(Lead.id, Lead.contact, Lead.created_at, Lead.archived, Lead.lat, Lead.lon, Lead.extent_sqft, Lead.land_extent, Lead.place, Lead.land_details,
                         Lead.mediator_name, Lead.mobile, Lead.analysis_id, Lead.ec_status).filter(Lead.archived.is_(False)).all())


def who(L: Any) -> str:
    return (L.mediator_name or "").strip() or L.mobile or "another number"
