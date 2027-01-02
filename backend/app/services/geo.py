"""TNREGINET registration geography: crawl once into the DB, then resolve villages locally."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Callable

from sqlalchemy.orm import Session

from ..models import GeoVillage
from .browser import browser_session
from .lead_text import same_name
from .tnreginet import PORTAL, open_ec_form, parse_options

_JS_CALL = """async ([action, value])=>{
  const csrf=document.querySelector('input[name=_csrf]').value;
  const r=await fetch(`webHP?requestType=ApplicationRH&actionVal=${action}&queryType=Select&screenId=8400001&comboValue=${encodeURIComponent(value)}&_csrf=${csrf}`,
    {method:'POST',headers:{'X-Requested-With':'XMLHttpRequest'}});
  return await r.text();
}"""


def norm_place(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\b(village|panchayat|town|municipality|taluk|taluka)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def crawl_geo(progress: Callable[[str], None] | None = None, headless: bool = True) -> list[dict[str, str]]:
    say = progress or (lambda _m: None)
    rows: list[dict[str, str]] = []
    with browser_session(headless=headless) as (_b, _c, page):
        page.set_default_timeout(60000)
        say("Opening TNREGINET")
        open_ec_form(page)

        def call(action: str, value: str) -> list[tuple[str, str]]:
            return parse_options(page.evaluate(_JS_CALL, [action, value]))

        zones = [(v, l) for v, l in parse_options(
            "".join(f"<option value='{v}'>{l}</option>" for v, l in
                    page.eval_on_selector("#cmb_Zone", "s=>[...s.options].map(o=>[o.value,o.text.trim()])")))
                 if v != "-1"]
        for zi, (zid, zname) in enumerate(zones, 1):
            for did, dname in [o for o in call("loadDistrictCombo", zid) if o[0] != "-1"]:
                sros = [o for o in call("loadSroCombo", did) if o[0] != "-1" and not o[0].endswith(":0")]
                for sid, sname in sros:
                    for vid, vname in [o for o in call("loadVillageCombo", sid) if o[0] != "-1"]:
                        rows.append({
                            "zone_id": zid, "zone": zname, "district_id": did, "district": dname,
                            "sro_id": sid, "sro": sname, "village_id": vid, "village": vname,
                            "village_norm": norm_place(vname),
                        })
                say(f"Zone {zi}/{len(zones)} · {zname} · {dname}: {len(rows)} villages so far")
    return rows


def replace_geo(db: Session, rows: list[dict[str, str]]) -> int:
    db.query(GeoVillage).delete()
    db.bulk_insert_mappings(GeoVillage, rows)
    db.commit()
    return len(rows)


def _sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = SequenceMatcher(None, a, b).ratio()
    if a.startswith(b) or b.startswith(a):
        r = max(r, 0.88)
    return r


def resolve_village(db: Session, village: str, taluk: str = "", district: str = "", limit: int = 5) -> list[dict[str, Any]]:
    """Rank registration villages for a revenue/panchayat village name (plus taluk/district hints)."""
    v = norm_place(re.sub(r"^\s*of\s+", "", village, flags=re.I))  # TNRERA has 'of Gerugambakkam'
    if len(v) < 3:
        return []
    q = db.query(GeoVillage).filter(GeoVillage.village_norm.like(f"{v[:3]}%"))
    cands = q.limit(3000).all()
    t, d = norm_place(taluk), norm_place(district)
    scored = []
    for g in cands:
        s = _sim(v, g.village_norm)
        if s < 0.7:
            continue
        if t and _sim(t, norm_place(g.sro)) >= 0.85:
            s += 0.1
        if d and (_sim(d, norm_place(g.district)) >= 0.85 or _sim(d, norm_place(g.zone)) >= 0.85):
            s += 0.06
        scored.append((s, g))
    if not scored:  # the same Tamil name with another first letter: 'Gerugambakkam' is 'Kerugambakkam' on the portal
        ids = [i for i, n in db.query(GeoVillage.id, GeoVillage.village_norm).all() if n and same_name(n, v)]
        for g in db.query(GeoVillage).filter(GeoVillage.id.in_(ids[:200])).all():
            near = any(a and _sim(a, norm_place(b)) >= 0.85 for a in (t, d) for b in (g.sro, g.district, g.zone))
            scored.append((_sim(v, g.village_norm) - 0.05 + 0.1 * near, g))
    scored.sort(key=lambda x: -x[0])
    return [
        {"score": round(s, 3), "confidence": round(min(1.0, s), 2), "zone": g.zone, "district": g.district, "sro": g.sro, "village": g.village,
         "zone_id": g.zone_id, "district_id": g.district_id, "sro_id": g.sro_id, "village_id": g.village_id}
        for s, g in scored[:limit]
    ]
