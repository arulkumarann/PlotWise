"""The words of a lead: its title, and the checks on what Gemini rewrote.

Gemini reads the chat and writes the boxes of the lead in clean English (typos fixed, Tamil translated). Two things it must never change are
checked here in code, against what the sender really typed: the numbers, and the place ("Thiyour" is Thaiyur, not Thiruporur).
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Callable, Iterable

from . import lead_fields as F

_TAMIL = re.compile("[\u0B80-\u0BFF]")


# ------------------------------------------------------------------ numbers
def numbers(text: str) -> set[float]:
    """Every number in a text; '60.40' also counts as 60 and 40, because shares are typed that way."""
    out: set[float] = set()
    for m in re.findall(r"\d+(?:[.,]\d+)*", text or ""):
        for part in (m.replace(",", ""), *re.split(r"[.,]", m)):
            try:
                out.add(float(part))
            except ValueError:
                pass  # '3.12.5': its parts are counted
    return out


def typed(text: str, have: set[float], instead: str = "") -> str:
    """The text if the sender typed every number in it, else `instead`."""
    return text if numbers(text) <= have else instead


def typed_parts(text: str, have: set[float]) -> str:
    """The land details without the parts that hold a number nobody typed. Small counts stay: 'one km' becomes '1 km'."""
    ok = have | {float(i) for i in range(1, 13)}
    parts = re.split(r"(?<=[,;\n])\s*|(?<=\.)\s+", text or "")
    return " ".join(p for p in parts if numbers(p) <= ok).strip().rstrip(",;")


# ------------------------------------------------------------------ places
_SOUNDS = (("zh", "l"), ("ph", "p"), ("bh", "p"), ("th", "t"), ("dh", "t"), ("gh", "k"), ("kh", "k"), ("ch", "s"), ("sh", "s"),
           ("b", "p"), ("d", "t"), ("g", "k"), ("c", "k"), ("j", "s"), ("z", "s"), ("w", "v"), ("q", "k"), ("x", "ks"))


def sound(word: str) -> str:
    """How a Tamil place name sounds, whatever the spelling: 'Sriperumputhur' and 'Sriperumbudur' give the same letters."""
    w = re.sub(r"[^a-z]", "", word.lower())
    for a, b in _SOUNDS:
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouyh]", "", w))


def _like(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def same_name(a: str, b: str) -> bool:
    return a.lower() == b.lower() or sound(a) == sound(b) and _like(a, b) >= 0.6


def _words(text: str) -> list[str]:
    """The words of a text, and each two that stand next to each other as one ('Kotti vakkam')."""
    w = re.findall(r"[A-Za-z]+", text or "")
    return w + [a + b for a, b in zip(w, w[1:])]


def villages(names: Iterable[str]) -> set[str]:
    """Which of these words are names of villages (the registration portal's list), in lower case."""
    from ..db import session_scope
    from ..models import GeoVillage
    want = {n.lower() for n in names}
    if not want:
        return set()
    with session_scope() as db:
        return {v for (v,) in db.query(GeoVillage.village_norm).filter(GeoVillage.village_norm.in_(want)).distinct().all()}


def right_places(texts: list[str], source: str, known: Callable[[Iterable[str]], set[str]] = villages) -> list[str]:
    """Puts back a place name that was changed into another place. A new word that sounds like one the sender typed is a typo fixed; a new
    word that is some village's name, and only looks like a word the sender typed, is not."""
    typed_words = [w for w in _words(source) if len(w) >= 4]
    low = {w.lower() for w in typed_words}
    new = {w for t in texts for w in re.findall(r"[A-Za-z]{5,}", t) if w.lower() not in low and not any(same_name(w, x) for x in typed_words)}
    other = known(new) if new and typed_words else set()
    back: dict[str, str] = {}
    for w in new:
        if w.lower() in other:
            best = max(typed_words, key=lambda x: _like(w, x))
            if _like(w, best) >= 0.6:
                back[w] = best[:1].upper() + best[1:]
    return [re.sub(r"[A-Za-z]{5,}", lambda m: back.get(m.group(0), m.group(0)), t) for t in texts]


def stated_place(place: str, source: str) -> str:
    """The place, unless not one of its words comes from the chat. A chat in Tamil letters cannot be compared like this."""
    if not place or _TAMIL.search(source or ""):
        return place
    words = _words(source)
    return place if any(same_name(p, w) for p in re.findall(r"[A-Za-z]{3,}", place) for w in words) else ""


# ------------------------------------------------------------------ the title
_NOT_A_PLACE = re.compile(r"\d|\b(direct|owners?|single|family|clear|title|dry|wet|dryland|wetland|punjai|nanjai|patta|corner|fac(?:e|ing)|suitable|approved|sale|distance|documents?|"
                          r"maintenance|registration|charges|white|plot|building|negotiable|property|land|available|urgent|immediate|good location)\b", re.I)
_SAYS_WHERE = re.compile(r"\b(near|from|road|rd|village|nagar|town|colony|salai|highway|bypass|junction|opp|opposite|behind|backside)\b", re.I)


def place_of(L: Any) -> str:
    """The lead's place; for a lead read before places had a box of their own, the first part of its land details that looks like one."""
    if (getattr(L, "place", "") or "").strip():
        return " ".join(L.place.split())
    text = re.sub(r"^\W+", "", L.land_details or "")
    parts = [" ".join(re.sub(r"^\W*(?:location|place|area|site|village)\s*(?:is|at|[:\-])\s*", "", p, flags=re.I).split()).strip(" .-:") for p in re.split(r"[,;|\n]|\.\s", text)]
    parts = [p for p in parts if len(p) > 2]
    best = next((p for p in parts if not _NOT_A_PLACE.search(p)), None) or next((p for p in parts if _SAYS_WHERE.search(p)), parts[0] if parts else "")
    return best if len(best) <= 60 else best[:60].rsplit(" ", 1)[0] + "…"


# sizes, distances, road widths and every other number: the title is the name of the area only
_AMOUNT = re.compile(r"[~₹+]?\s*\b\d[\d.,/]*\s*(?:['’\"]+\s*)?(?:st|nd|rd|th)?\s*[-–]?\s*(?:(?:acres?|acers?|acs?|cents?|grounds?|g|sq\.?\s?(?:ft|feet|yards?|yds?|mtrs?|m)|sqft|sqyd|feets?|ft|k\.?ms?|kilomet(?:er|re)s?|met(?:er|re)s?|mtrs?|mts?|m|"
                     r"min(?:ute)?s?|crores?|cr|lakhs?|lacs?|l|way|lanes?|plots?)\b\.?)?", re.I)
_LEADING = re.compile(r"^(?:(?:just|only|about|distance|total|extent|extant|minimum|minimam|size|land|site|away|road|from|of|in|at|on|to|near|nearby|by|the|and|is)\b[\s:,.\-–&]*)+", re.I)
_TRAILING = re.compile(r"(?:[\s:,.\-–&(]+(?:about|distance|total|extent|extant|minimum|minimam|size|away|from|of|in|at|on|to|near|nearby|by|the|and|is|with)\b)+[\s:,.\-–&]*$", re.I)


def area(L: Any) -> str:
    """The name of the lead's area without any number: '3.5 km from Padappai Main road' -> 'Padappai Main road'. Empty when it is not known."""
    place = place_of(L)
    if re.search(r"\d", place):
        place = re.sub(r"\d+", "", _AMOUNT.sub(" ", place))
        place = _TRAILING.sub("", _LEADING.sub("", " ".join(place.split()).strip(" .,:;-–&")))
    place = re.sub(r"\(\s*[^\w)]*(?:(?:minimum|minimam|total|extent|about)\W*)?\)", "", place, flags=re.I)
    if place.count("(") > place.count(")"):
        place = place.replace("(", " ")
    return " ".join(place.split()).strip(" .,:;-–&")


def title(L: Any) -> str:
    """What a lead is called everywhere: its area, without numbers and not the person who sent it. 'Kattankulathur'."""
    return area(L) or "Area not given"


def with_size(L: Any) -> str:
    """The same land where one title is not enough to tell two lands apart (before deleting, in the log): '45 acres, Kattankulathur'."""
    size = F.tidy_extent(L.land_extent or "")
    if (not size or len(size) > 40) and L.extent_sqft:
        size = F.size_text(L.extent_sqft)
    place = place_of(L)
    if size and place.lower().startswith(size.lower()):
        size = ""
    return ", ".join(x for x in (size, place) if x) or "Land without details"
