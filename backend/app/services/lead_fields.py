"""Plain-number helpers for leads: land extents, prices and JV shares as people write them in chat.

Gemini reads the chat; the arithmetic is done here, in code, so a price is never "calculated" by a language model.
"""
from __future__ import annotations

import re
from typing import Any

# one unit in square feet
UNIT_SQFT: dict[str, float] = {
    "acre": 43560.0, "cent": 435.6, "ground": 2400.0, "sqft": 1.0, "sqyd": 9.0, "sqm": 10.7639, "hectare": 107639.1,
}
SCALE_INR: dict[str, float] = {"crore": 1e7, "lakh": 1e5, "thousand": 1e3, "rupee": 1.0}

_UNIT_WORDS: list[tuple[str, str]] = [  # (regex on a lower-cased word, canonical unit). Order matters.
    (r"acers?|acres?|acares?|acrs?|ac", "acre"),
    (r"cents?|cnt", "cent"),
    (r"grounds?|grd?s?|kuzhi|mani", "ground"),
    (r"sq\.?\s?ft|sqft|sft|square\s?feet|square\s?foot", "sqft"),
    (r"sq\.?\s?m|sqm|square\s?met(?:er|re)s?", "sqm"),
    (r"(?:sq\.?\s?)?(?:yards?|yds?)|sqyds?|gajam|gaj", "sqyd"),  # "4000 sq yard" (see _prep: the words are read one at a time)
    (r"hectares?|ha", "hectare"),
]
_SCALE_WORDS: list[tuple[str, str]] = [
    (r"crores?|cr|cror", "crore"),
    (r"lakhs?|lacs?|lak|l", "lakh"),
    (r"thousand|k", "thousand"),
]
_NUM = r"(\d+(?:[.,]\d+)?)"


def _canon(word: str, table: list[tuple[str, str]]) -> str | None:
    w = word.lower().strip(". ")
    for pat, canon in table:
        if re.fullmatch(pat, w):
            return canon
    return None


def _f(s: str) -> float:
    return float(s.replace(",", ""))


def extent_to_sqft(value: Any, unit: Any) -> float | None:
    """value + a unit name (acre, cent, ground, sqft, sqm, hectare) -> square feet."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    u = _canon(str(unit or ""), _UNIT_WORDS) or str(unit or "").lower().strip()
    f = UNIT_SQFT.get(u)
    return round(v * f, 1) if f and v > 0 else None


def _prep(text: str) -> str:
    """'sq yard', 'sq ft', 'sq.m' -> one word each, because the extent reader looks at one word after the number."""
    t = re.sub(r"\bsq\.?\s*(?:yards?|yds?|yd)\b", "sqyd", text or "", flags=re.I)
    t = re.sub(r"\bsq\.?\s*(?:ft|feet|foot)\b", "sqft", t, flags=re.I)
    return re.sub(r"\bsq\.?\s*(?:m|mtrs?|meters?|metres?)\b", "sqm", t, flags=re.I)


def parse_extent(text: str) -> float | None:
    """'1.25 Acres', '8 grounds', '11 ACER DRY LAND', '2 acres 50 cents', '4000 sq yard' -> square feet (parts are added)."""
    total, found = 0.0, False
    for m in re.finditer(_NUM + r"\.?\s*([a-zA-Z][a-zA-Z.\s]{0,12}?)(?=\d|[^a-zA-Z.\s]|\s|$)", _prep(text)):
        num = m.group(1)
        for word in re.findall(r"[a-zA-Z.]+", m.group(2)):
            sq = extent_to_sqft(_f(num), _canon(word, _UNIT_WORDS) or "")
            if sq:
                total += sq
                found = True
                break
    return round(total, 1) if found else None


_UNIT_NAMES = {"acre": ("acre", "acres"), "cent": ("cent", "cents"), "ground": ("ground", "grounds"), "sqft": ("sqft", "sqft"), "sqyd": ("sq yard", "sq yards"),
               "sqm": ("sq metre", "sq metres"), "hectare": ("hectare", "hectares")}


def unit_text(value: Any, unit: Any) -> str:
    """1.25 and 'acre' -> '1.25 acres'."""
    u = _canon(str(unit or ""), _UNIT_WORDS) or str(unit or "").lower().strip()
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ""
    return f"{v:g} {_UNIT_NAMES[u][v != 1]}" if u in _UNIT_NAMES and v > 0 else ""


def tidy_extent(text: str) -> str:
    """'44.acr', '15grd', '11 ACER' -> '44 acres', '15 grounds', '11 acres'. A text that says more than one number and a unit stays as it is."""
    t = " ".join((text or "").split())
    m = re.fullmatch(r"\W*(\d[\d,]*(?:\.\d+)?)[\W_]*([a-zA-Z]+(?:[\s.]+[a-zA-Z]+)?)\W*", _prep(t))
    return (unit_text(m.group(1).replace(",", ""), m.group(2)) if m else "") or t


def size_text(sqft: float) -> str:
    """A size known only in square feet, in the unit people use for it."""
    return f"{round(sqft / UNIT_SQFT['acre'], 2):g} acres" if sqft >= UNIT_SQFT["acre"] else f"{round(sqft / UNIT_SQFT['ground'], 1):g} grounds" if sqft >= UNIT_SQFT["ground"] else f"{round(sqft):,} sqft"


def price_text(amount: Any, scale: Any, basis: Any) -> str:
    """1.4, 'crore', 'per_ground' -> '1.4 crore per ground'."""
    s = _canon(str(scale or ""), _SCALE_WORDS) or str(scale or "").lower().strip()
    if s not in SCALE_INR or amount_to_inr(amount, scale) is None:
        return ""
    unit = {"per_acre": " per acre", "per_ground": " per ground", "per_cent": " per cent", "per_sqft": " per sqft", "total": " in total"}.get(str(basis or "").lower(), "")
    return (f"₹{float(amount):,.10g}" if s == "rupee" else f"{float(amount):g} {s}") + unit


def amount_to_inr(amount: Any, scale: Any) -> float | None:
    try:
        a = float(amount)
    except (TypeError, ValueError):
        return None
    f = SCALE_INR.get(_canon(str(scale or ""), _SCALE_WORDS) or str(scale or "").lower().strip(), None)
    return a * f if f and a > 0 else None


def ask_per_sqft(amount_inr: float | None, basis: str | None, extent_sqft: float | None) -> float | None:
    """The asking land price per sqft. basis: per_acre | per_ground | per_cent | per_sqft | total."""
    if not amount_inr or amount_inr <= 0:
        return None
    b = (basis or "").lower()
    if b == "per_sqft":
        return round(amount_inr, 2)
    unit = {"per_acre": "acre", "per_ground": "ground", "per_cent": "cent"}.get(b)
    if unit:
        return round(amount_inr / UNIT_SQFT[unit], 2)
    if b == "total" and extent_sqft and extent_sqft > 0:
        return round(amount_inr / extent_sqft, 2)
    return None


_MONEY = re.compile(_NUM + r"\s*(crores?|cror|cr|lakhs?|lacs?|lak|l)\b", re.I)
_RUPEE = re.compile(r"(?:rs\.?|₹|inr)\s*(\d[\d,]*(?:\.\d+)?)", re.I)
_PER = re.compile(r"\b(?:per|/|a)\s*(acres?|acers?|grounds?|cents?|sq\.?\s?ft|sqft)\b", re.I)


def parse_price(text: str, extent_sqft: float | None) -> tuple[float | None, float | None]:
    """Best-effort read of an outright price line -> (asking INR per sqft, advance INR). Gemini's structured answer wins;
    this is for a hand-edited line and for a backstop. 'Per ground 1.40 crores', '9cr per acre', 'Total rate 37 crore'."""
    t = text or ""
    advance = None
    adv = re.search(r"advance\s*[-:]?\s*" + _NUM + r"\s*(crores?|cror|cr|lakhs?|lacs?|lak|l)\b", t, re.I) or \
        re.search(_NUM + r"\s*(crores?|cror|cr|lakhs?|lacs?|lak|l)\b\s*advance", t, re.I)
    if adv:
        advance = amount_to_inr(_f(adv.group(1)), adv.group(2))
        t = t.replace(adv.group(0), " ")
    if re.search(r"\b\d{1,2}\s*[:/]\s*\d{1,2}\b", t) and not _PER.search(t):
        return None, advance  # a ratio line: a JV, not a price
    m = _MONEY.search(t)
    if m:
        inr = amount_to_inr(_f(m.group(1)), m.group(2))
    else:
        r = _RUPEE.search(t)  # 'Rs 4500 per sqft', '₹4,500/sqft'
        if not r:
            return None, advance
        inr = _f(r.group(1))
    per = _PER.search(t)
    if per:
        word = per.group(1).lower().replace(" ", "").replace(".", "")
        basis = "per_sqft" if word.startswith("sq") else "per_" + (_canon(word, _UNIT_WORDS) or "")
        return ask_per_sqft(inr, basis, extent_sqft), advance
    return ask_per_sqft(inr, "total", extent_sqft), advance


def parse_ratio(text: str) -> tuple[float, float] | None:
    """'60:40', '50/50', 'Ratio - 60:40' -> (60, 40)."""
    m = re.search(r"\b(\d{1,2}(?:\.\d)?)\s*[:/]\s*(\d{1,2}(?:\.\d)?)\b", text or "")
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    return (a, b) if a > 0 and b > 0 and abs(a + b - 100) < 0.6 else None


def landowner_share(ratio: tuple[float, float] | None, order: str, stated: Any = None) -> float | None:
    """The landowner's percentage of a JV. `stated` is what the chat said outright (Gemini); else the Settings rule for
    which side of 'A:B' is the landowner's. An even split needs no rule. Unknown stays None: a person must say."""
    try:
        s = float(stated)
        if 0 < s < 100:
            return s
    except (TypeError, ValueError):
        pass
    if not ratio:
        return None
    a, b = ratio
    if abs(a - b) < 0.5:
        return a
    return {"first_is_landowner": a, "second_is_landowner": b}.get(order)


def mobile_of(wa_id: str) -> str:
    """919884844879 -> 9884844879 (a plain Indian mobile number as the sheet shows it)."""
    d = re.sub(r"\D", "", wa_id or "")
    return d[2:] if len(d) == 12 and d.startswith("91") else d


def road_feet(text: str) -> float | None:
    """'Road width 50 feet road', '30 FEET ROAD', '80 ft road', '2 Rd 30 Feet' -> the first width in feet."""
    m = re.search(_NUM + r"\s*(?:feet|foot|ft|')", text or "", re.I)
    return _f(m.group(1)) if m else None
