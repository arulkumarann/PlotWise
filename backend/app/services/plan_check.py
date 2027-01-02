"""Is a layout's EC search going to work? Each problem is found before anyone types a CAPTCHA for it.

level "stop": the layout is not searched at all until it is fixed. level "check": it is searched, but probably in the wrong place or for
the wrong survey numbers."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from ..models import GeoVillage, Layout, ReraProject
from . import geo, tnrera

_SURVEY = re.compile(r"\d+[A-Z]?(?:/[A-Z0-9]+)?", re.I)
_VILLAGE_LIST = re.compile(r"\bof\s+([A-Z][A-Za-z.' ]{2,40}?)\s*(?:/?\s*(?:Town\s+)?Panchayat\s*)?[/ ]\s*Village", re.I)


def villages_named(details: str) -> list[str]:
    """The villages of a registration that each have their own survey numbers: 'S.No. 41/1 of Kongadu Village and S.Nos.20/1 of
    Sasthirambakkam Village' -> both."""
    starts = [m.end() for rx in (tnrera._TOWN_LABEL, tnrera._LAND_LABEL) for m in rx.finditer(details or "")]
    out: list[str] = []
    at = 0
    for m in _VILLAGE_LIST.finditer(details or ""):
        if any(at <= s <= m.start() for s in starts):
            name = m.group(1).strip()
            if name.lower() not in (n.lower() for n in out):
                out.append(name)
            at = m.end()
    return out


def _alike(a: str, b: str) -> float:
    return geo._sim(geo.norm_place(a), geo.norm_place(b))


def problems(db: Session, lay: Layout) -> list[dict[str, str]]:
    if not lay.enabled or not lay.plan:
        return []  # left out, or not prepared yet
    if lay.other_key and not lay.survey_numbers:
        return []  # found on the websites without a survey number: it counts for the price, there is no EC to search
    out: list[dict[str, str]] = []

    def add(level: str, text: str) -> None:
        if text not in (o["text"] for o in out):
            out.append({"level": level, "text": text})

    by_hand = (lay.provenance or {}).get("plan", {}).get("source") == "user"
    numbers = lay.survey_numbers or []
    planned = [str(s) for e in lay.plan for v in e.get("villages", []) for s in v.get("surveys") or []]
    for e in lay.plan:
        vills = [v for v in e.get("villages", []) if v.get("village")]
        if not (e.get("zone") and e.get("district") and e.get("sro")) or not vills:
            name = (vills[0]["village"] if vills else "") or lay.village
            add("stop", f"The village “{name}” is not in the portal's list. Choose the office and the village" if name
                else "The registration names no village. Choose the office and the village")
            continue
        for v in vills:
            if not v.get("surveys"):
                add("stop", f"No survey number for {v['village']}. Add it")
            for s in v.get("surveys") or []:
                if not _SURVEY.fullmatch(tnrera.survey_token(str(s)).strip()):
                    add("check", f"“{s}” is not a survey number. Correct it")
            if not db.query(GeoVillage.id).filter_by(sro=e["sro"], district=e["district"], village=v["village"]).first():
                add("check", f"{v['village']} is not in the list of the {e['sro']} office. Choose the office and the village again")
    if by_hand:
        same = set(planned) == set(tnrera.search_surveys(numbers))
        if not same and any(map(tnrera.is_town, numbers)) and not any("/" in s for s in planned):
            add("check", f"This is a city layout: its T.S. No. is {', '.join(tnrera.search_surveys(numbers)[:6])}, but the plan searches {', '.join(planned[:6])}")
        return out
    top = lay.plan[0]
    chosen = next((v["village"] for v in top.get("villages", []) if v.get("village")), "")
    if top.get("sro") and chosen and lay.village:
        like = _alike(lay.village, chosen)
        near = any(_alike(h, top[k]) >= 0.85 for h in (lay.taluk, lay.district) if h for k in ("sro", "district", "zone") if top.get(k))
        if like < 0.88 and not near or like < 0.8:
            add("check", f"The registration says {lay.village}, the closest on the portal is {chosen} ({top['sro']} office). Check that it is the same place")
        elif not near and (like < 1 or "similar villages" in (top.get("note") or "")):
            add("check", f"The portal has more than one village like {lay.village}. {chosen} of the {top['sro']} office was chosen: check it")
    guessed = tnrera.full_numbers([n for n in numbers if tnrera.is_town(n)])[1]
    p = db.get(ReraProject, lay.rera_no) if lay.rera_no else None
    if p is not None and not guessed:
        guessed = tnrera.unsure_town_numbers(p.description or "")
    if guessed and any("/" in s for s in planned):
        add("check", f"T.S. No. {', '.join(dict.fromkeys(guessed))} can be read in two ways in the registration. Check the survey numbers")
    named = villages_named(p.description or "") if p is not None else []
    if len(named) > 1 and len({v.get("village") for e in lay.plan for v in e.get("villages", [])}) < len(named):
        add("check", f"The registration is in {len(named)} villages ({', '.join(named[:4])}), but only {chosen or named[0]} is searched. Add the others")
    return out
