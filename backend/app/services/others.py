"""Nearby layouts that are not on TNRERA's list. Two sources:

  cmda  layouts approved by CMDA, read from its public website (cmda.py): survey numbers, village, plots. Only around Chennai.
  web   developments that property websites name in a village (web_layouts.py): name, developer, sometimes plots and survey numbers.

Neither gives a place on the map. Plots of one village are numbered from one end to the other, so a layout is put where TNRERA's layout with
the nearest survey number in the same village is. Measured on TNRERA's own 4,570 layouts with a map point: half are within 0.1 km when the
survey number is the same, 0.5 km when it is up to 10 away; with the middle of the village alone, half are within 1 km.
"""
from __future__ import annotations

import re
import statistics
import threading
import time
from collections import Counter, defaultdict
from datetime import date, datetime
from difflib import SequenceMatcher, get_close_matches
from typing import Any, Callable, Iterable

import httpx
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..db import session_scope
from ..models import AppSetting, Layout, OtherLayout, ReraProject, VillageSearch, now
from ..settings_schema import effective
from . import cmda, tnrera, web_layouts
from .lead_text import sound

CHENNAI_AREA = re.compile(r"chenn|cheng|kanch|tiruva?ll|thiruva?ll", re.I)  # the districts CMDA works in, in all their spellings
ONE_VILLAGE_KM = 5.0
NEAR_NUMBER = 60  # a survey number further away than this says no more than the village itself
GAP_S = 0.5  # between two plans: about one a second with the download itself
TRIES = 4
PRICED_KM = 5.0
UNSURE_KM = 4.0  # the website names a place that TNRERA does not know ('Bagalur Road'): it is listed, but its price is not used
_LIST_READ = "cmda_read_at"


# ---------------------------------------------------------------- names and numbers
def village_key(name: str) -> str:
    """'Thiruninravur – ‘B’ Village' -> 'thiruninravur'"""
    n = re.sub(r"[^a-z ]", " ", re.sub(r"\(.*", "", (name or "").lower().split(",")[0]))
    n = re.sub(r"[^a-z]", "", re.sub(r"\b(?:vill?a?ge?|panchayat|town|taluk|[a-z]|i{1,3}|iv)\b", " ", n))
    return re.sub(r"^of(?=.{4})", "", n)  # TNRERA has 'of Tambaram' and 'ofGerugambakkam'


def _numbers(surveys: Iterable[str]) -> set[str]:
    return set(tnrera.full_numbers([re.sub(r"^T\.S\.\s*", "", s) for s in surveys or []])[0])


def _base(n: str) -> str:
    return re.match(r"\d+", n).group(0)


def same_land(a: str, b: str) -> bool:
    """'181/1' and '181/1A' are the same land (it was divided later), and so are '181' and '181/2'; '181/1' and '181/12' are not."""
    if "/" not in a or "/" not in b:
        return _base(a) == _base(b)
    short, long = sorted((a, b), key=len)
    return long.startswith(short) and not (short != long and short[-1].isdigit() and long[len(short)].isdigit())


class _Row:
    __slots__ = ("reg", "plots", "nos", "bases", "village", "taluk", "district", "lat", "lon", "name")

    def __init__(self, reg, plots, surveys, village, taluk, district, lat, lon, name):
        self.reg, self.plots, self.village, self.taluk, self.district, self.lat, self.lon, self.name = reg, plots, village, taluk, district, lat, lon, name
        self.nos = _numbers(surveys)
        self.bases = {int(_base(n)) for n in _numbers(s for s in surveys or [] if not s.startswith("T.S"))}


class Places:
    """TNRERA's list, arranged to answer two questions: is this layout on it, and where is this village?"""

    def __init__(self, db: Session, chennai_only: bool = False) -> None:
        wrong = tnrera.wrong_locations(db)
        self.by_village: dict[str, list[_Row]] = defaultdict(list)
        self.by_number: dict[str, list[_Row]] = defaultdict(list)
        cols = (ReraProject.reg_no, ReraProject.plots, ReraProject.survey_numbers, ReraProject.village, ReraProject.taluk, ReraProject.district,
                ReraProject.lat, ReraProject.lon, ReraProject.project_name, ReraProject.description)
        for reg, plots, surveys, village, taluk, district, lat, lon, name, text in db.query(*cols).all():
            if chennai_only and district and not CHENNAI_AREA.search(district):
                continue
            ok = lat is not None and lon is not None and reg not in wrong
            r = _Row(reg, plots, surveys, village or "", taluk or "", district or "", lat if ok else None, lon if ok else None, name or "")
            r.nos |= set(re.findall(r"(?<![\d/])\d{1,4}/\d{1,3}(?:[A-Z]\d*)*", (text or "").rpartition("Village")[0]))  # also '461/1E1 461/1E2', without a comma, and the numbers of a second village
            self.by_village[village_key(r.village)].append(r)
            for n in r.nos:
                if "/" in n:
                    self.by_number[n].append(r)
        self.by_village.pop("", None)
        self._names = list(self.by_village)
        self._sounds: dict[str, list[str]] = defaultdict(list)
        for n in self._names:
            self._sounds[sound(n)].append(n)
        self._same: dict[str, tuple[list[str], list[str]]] = {}
        self.bodies: dict[str, tuple[float, float]] = {}  # where each local body is, from the layouts already placed

    def _spellings(self, village: str) -> tuple[list[str], list[str]]:
        """(the names that sound the same, other names that are written almost the same)"""
        key = village_key(village)
        if not key:
            return [], []
        if key not in self._same:
            same = [n for n in self._sounds.get(sound(key), []) if SequenceMatcher(None, n, key).ratio() >= 0.6]
            close = [n for n in get_close_matches(key, self._names, n=6, cutoff=0.87) if n not in same and sound(n)[:1] == sound(key)[:1] and n[:3] not in ("mel", "kee", "kil")]
            self._same[key] = (same, close)
        return self._same[key]

    def same_village(self, village: str) -> list[_Row]:
        """The registrations of this village, however its name is spelled."""
        names = dict.fromkeys(n for part in (village or "").split(",") for tier in self._spellings(part) for n in tier)  # 'Kuthambakkam, Nemam': land in two villages
        return [r for n in names for r in self.by_village[n]]

    def around(self, lat: float, lon: float, deg: float = 0.06) -> list[_Row]:
        """The registrations within about 6 km. One without a map point counts when the other layouts of its village lie there."""
        def near(r: _Row) -> bool:
            return r.lat is not None and abs(r.lat - lat) < deg and abs(r.lon - lon) < deg
        out = []
        for rows in self.by_village.values():
            here = [r for r in rows if near(r)]
            out += here
            if 2 * len(here) > sum(r.lat is not None for r in rows):
                out += [r for r in rows if r.lat is None]
        return out

    def _placed(self, village: str) -> list[_Row]:
        """...those with a map point; names that are only written alike count when there is nothing better."""
        for names in self._spellings(village):
            if rows := [r for n in names for r in self.by_village[n] if r.lat is not None]:
                return rows
        return []

    def registration(self, village: str, surveys: Iterable[str], plots: int | None, district: str = "") -> str:
        """The TNRERA number of this layout, '' when it is not on the list. When in doubt it counts as registered: a layout shown as
        "not in TNRERA" must really not be there."""
        nos = _numbers(surveys)
        if not nos:
            return ""
        best, most = "", 0
        for r in self.same_village(village):
            n = sum(any(same_land(a, b) for b in r.nos) for a in nos)
            if not n and plots and plots >= 8 and r.plots == plots and {_base(a) for a in nos} & {_base(b) for b in r.nos}:
                n = 0.5
            if n > most:
                best, most = r.reg, n
        if best:
            return best
        seen = Counter(id(r) for n in nos if "/" in n for r in self.by_number.get(n, ()))  # listed under another village
        rows = {id(r): r for n in nos for r in self.by_number.get(n, ())}
        for i, n in seen.most_common():
            r = rows[i]
            if r.district and (sound(r.district) != sound(district) if district and not CHENNAI_AREA.search(district) else not CHENNAI_AREA.search(r.district)):
                continue
            if (n >= 2 or n and (plots or 0) >= 50) and plots and r.plots == plots or n >= 3 and n >= 0.6 * len(nos) and (r.plots is None or not plots or r.plots <= 1.1 * plots):
                return r.reg
        return ""

    def _groups(self, rows: list[_Row]) -> list[list[_Row]]:
        """Two villages can have the same name: the layouts that lie together are one village."""
        groups: list[list[_Row]] = []
        for r in rows:
            near = [g for g in groups if any(tnrera.haversine_km(r.lat, r.lon, x.lat, x.lon) <= ONE_VILLAGE_KM for x in g[:12])]
            groups = [g for g in groups if g not in near] + [[r, *(x for g in near for x in g)]]
        return sorted(groups, key=len, reverse=True)

    def position(self, village: str, taluk: str, district: str, surveys: Iterable[str], body: str = "") -> dict[str, Any] | None:
        """{"lat", "lon", "about_km", "taluk", "district", "sure"}: where a layout of this village is, None when that cannot be said."""
        groups = self._groups(self._placed(village))
        if taluk and len(groups) > 1:
            groups = [g for g in groups if any(sound(x.taluk) == sound(taluk) for x in g)] or groups
        if district and len(groups) > 1:
            groups = [g for g in groups if any(sound(x.district) == sound(district) for x in g)] or groups
        if not groups:
            return None
        want = {int(_base(n)) for n in _numbers(s for s in surveys or [] if not s.startswith("T.S"))}

        def gap(g: list[_Row]) -> int:
            return min((abs(a - b) for x in g for b in x.bases for a in want), default=9999)

        # a few registrations have a wrong map point: most of the village's layouts lying together is enough
        sure = len(groups) == 1 or len(groups[0]) >= 4 and len(groups[0]) >= 0.75 * sum(len(g) for g in groups)
        if not sure:
            exact = [g for g in groups if gap(g) <= 1]
            at = self.bodies.get(body.lower()) if body else None
            if at:
                groups.sort(key=lambda g: tnrera.haversine_km(*at, statistics.median(x.lat for x in g), statistics.median(x.lon for x in g)))
            elif len(exact) == 1:
                groups = exact
            else:
                return None
        g = groups[0]
        near = gap(g)
        if near <= NEAR_NUMBER:
            at_rows = [x for x in g if any(abs(a - b) == near for b in x.bases for a in want)]
            about = 0.3 if near == 0 else 0.5 if near <= 3 else 1.0 if near <= 25 else 1.5
        else:
            at_rows, about = g, 2.0
        tal = Counter(x.taluk for x in g if x.taluk).most_common(1)
        dis = Counter(x.district for x in g if x.district).most_common(1)
        return {"lat": round(statistics.median(x.lat for x in at_rows), 6), "lon": round(statistics.median(x.lon for x in at_rows), 6), "about_km": about,
                "taluk": tal[0][0] if tal else "", "district": dis[0][0] if dis else "", "sure": sure}


def settle(db: Session) -> int:
    """Looks up every CMDA layout in TNRERA's list and puts the ones that are not there on the map. Done again after each new list, because
    a layout is often approved first and registered later. Returns how many are not on TNRERA's list."""
    rows = db.query(OtherLayout).filter(OtherLayout.source == "cmda", OtherLayout.read_at.isnot(None)).all()
    if not rows:
        return 0
    places = Places(db, chennai_only=True)
    left = []
    for o in rows:
        o.rera_no = "" if o.inside else places.registration(o.village, o.survey_numbers, o.plots)
        if not o.rera_no and not o.inside:
            left.append(o)
    first: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for again in (False, True):  # first the villages whose name is used once; they show where each local body is, which decides the others
        for o in left:
            p = places.position(o.village, "" if o.body else o.taluk, "" if o.body else o.district, o.survey_numbers, o.body if again else "")
            if p is None:
                o.lat = o.lon = o.about_km = None
                continue
            o.lat, o.lon, o.about_km = p["lat"], p["lon"], p["about_km"]
            if o.body or not o.taluk:  # an online approval says its taluk itself
                o.taluk, o.district = p["taluk"], p["district"]
            if not again and p["sure"] and o.body:
                first[o.body.lower()].append((p["lat"], p["lon"]))
        places.bodies = {k: (statistics.median(a for a, _ in v), statistics.median(b for _, b in v)) for k, v in first.items()}
    return len(left)


# ---------------------------------------------------------------- reading CMDA's list
def list_read_at(db: Session) -> datetime | None:
    row = db.get(AppSetting, _LIST_READ)
    return datetime.fromisoformat(row.value) if row and row.value else None


def counts(db: Session) -> dict[str, int]:
    """For the Data page: CMDA layouts read, still to read, and how many layouts from both sources are not on TNRERA's list."""
    q = db.query(OtherLayout).filter(OtherLayout.read_at.isnot(None))
    loose = q.filter(OtherLayout.rera_no == "", OtherLayout.same_as == "", OtherLayout.inside.is_(False))
    return {"cmda": q.filter(OtherLayout.source == "cmda").count(), "cmda_left": waiting(db), "other": loose.filter(OtherLayout.source == "cmda").count(),
            "web": loose.filter(OtherLayout.source == "web").count()}


def waiting(db: Session) -> int:
    """How many plans on the list are still to be read."""
    return db.query(OtherLayout).filter(OtherLayout.source == "cmda", OtherLayout.read_at.is_(None), OtherLayout.tries < TRIES).count()


def sync_cmda(say: Callable[[str], None] | None = None, c: httpx.Client | None = None, stop: Callable[[], bool] = lambda: False, gap: float = GAP_S) -> int:
    """Reads CMDA's list and then, one by one, the plans that were not read before. The first time that is about 1,600 plans and takes an
    hour or so; it goes on where it stopped. Returns how many plans were read."""
    say = say or (lambda _m: None)
    with session_scope() as db:
        first, this = int(effective(db)["nearby.from_year"]), now().year
        last = db.get(AppSetting, _LIST_READ)
        years = [y for y in range(first, this + 1) if last is None or y >= this - 1]  # the lists of older years no longer change
    own = c is None
    c = c or cmda.client()
    try:
        rows = cmda.fetch_list(years, c, say)
        with session_scope() as db:
            have = {k for (k,) in db.query(OtherLayout.key).filter(OtherLayout.source == "cmda").all()}
            for x in rows:
                if x["key"] not in have:
                    db.add(OtherLayout(source="cmda", survey_numbers=[], urls=[], **{k: x[k] for k in ("key", "no", "year", "approved", "body", "village", "url")}))
            db.merge(AppSetting(key=_LIST_READ, value=now().isoformat(timespec="seconds")))
        with session_scope() as db:
            todo = [(o.key, o.url, o.village) for o in db.query(OtherLayout).filter(OtherLayout.source == "cmda", OtherLayout.read_at.is_(None), OtherLayout.tries < TRIES)
                    .order_by(OtherLayout.tries, OtherLayout.year.desc(), OtherLayout.key).all()]
        done = lost = 0
        for i, (key, url, village) in enumerate(todo, 1):
            if stop():
                break
            try:
                facts = cmda.fetch_facts(url, c)
                lost = 0
            except httpx.HTTPError:
                facts, lost = None, lost + 1
                if lost >= 5:
                    raise cmda.CmdaError("CMDA's website stopped answering") from None
            except Exception:  # noqa: BLE001 - a broken PDF
                facts = {}
            with session_scope() as db:
                o = db.get(OtherLayout, key)
                o.tries += 1
                if facts:
                    o.village, o.taluk, o.district = village or facts.get("village", ""), facts.get("taluk", ""), facts.get("district", "")
                    o.plots, o.extent_sqft, o.survey_numbers, o.inside = facts.get("plots"), facts.get("extent_sqft"), facts.get("surveys") or [], bool(facts.get("inside"))
                    o.read_at = now()
                    done += 1
            if i % 10 == 0 or i == len(todo):
                say(f"Plan {i} of {len(todo)} read")
            if i % 100 == 0:  # what was read so far can be used already
                with session_scope() as db:
                    settle(db)
            time.sleep(gap)
        return done
    finally:
        if own:
            c.close()
        with session_scope() as db:
            settle(db)


# ---------------------------------------------------------------- names found on websites
def _registered_name(places: Places, name: str, village: str, at: dict[str, Any] | None) -> str:
    """The TNRERA number of a development with this name in or near the village, '' when there is none."""
    rows = {id(r): r for r in [*places.same_village(village), *(places.around(at["lat"], at["lon"]) if at else [])]}
    best, most = "", 0.84
    for r in rows.values():
        if r.name and (sim := tnrera.similarity(name, tnrera.clean_name(r.name))) > most:
            best, most = r.reg, sim
    return best


def save_found(db: Session, village: str, taluk: str, district: str, found: list[dict[str, Any]], places: Places | None = None) -> dict[str, int]:
    """Keeps what the websites named in a village. Returns {"found", "new": not on TNRERA's list}."""
    places = places or Places(db)
    middle = places.position(village, taluk, district, [])
    regs = {re.sub(r"[^a-z0-9]", "", r.reg.lower()): r.reg for g in places.by_village.values() for r in g}
    mine: list[OtherLayout] = []
    for x in found:
        said = x["village"].split(",")[0].strip()
        other = bool(said) and sound(village_key(said)) != sound(village_key(village))
        place = said if other and places.same_village(said) else village
        at = places.position(place, taluk, district, x["survey_numbers"]) or middle
        if at and middle and tnrera.haversine_km(at["lat"], at["lon"], middle["lat"], middle["lon"]) > 8:
            place, at = village, middle  # a village of that name somewhere else
        key = f"web:{re.sub(r'[^a-z0-9]', '', x['name'].lower())}:{village_key(place)}"[:200]
        o = db.get(OtherLayout, key)
        if o is None:
            o = OtherLayout(key=key, source="web", name=x["name"], village=place, survey_numbers=[], urls=[])
            db.add(o)
        o.developer, o.no, o.year = x["developer"] or o.developer or "", x["no"] or o.no or "", x["year"] or o.year
        o.plots, o.survey_numbers = x["plots"] or o.plots, x["survey_numbers"] or o.survey_numbers or []
        o.urls = [u for u in dict.fromkeys([*x["urls"], *(o.urls or [])]) if u.startswith("http")][:8]
        if x.get("price"):
            o.price, o.price_url = x["price"]["text"][:40], x["price"]["url"][:500]
        o.url, o.seen, o.read_at = o.urls[0] if o.urls else "", max(x["seen"], o.seen or 0), now()
        o.taluk, o.district = (at or {}).get("taluk") or taluk, (at or {}).get("district") or district
        o.lat, o.lon, o.about_km = (at["lat"], at["lon"], UNSURE_KM if other and place == village else at["about_km"]) if at else (None, None, None)
        o.rera_no = (regs.get(re.sub(r"[^a-z0-9]", "", x["rera_no"].lower())) or x["rera_no"] if x["rera_no"] else "") \
            or places.registration(place, x["survey_numbers"], x["plots"], o.district) or _registered_name(places, x["name"], place, at)
        mine.append(o)
    db.flush()
    for o in mine:
        twins = [t for t in db.query(OtherLayout).filter(OtherLayout.source == "web", OtherLayout.key.startswith(o.key.rsplit(":", 1)[0] + ":", autoescape=True), OtherLayout.lat.isnot(None)).all()
                 if o.lat is not None and tnrera.haversine_km(o.lat, o.lon, t.lat, t.lon) <= 8]
        reg = next((t.rera_no for t in [o, *twins] if t.rera_no), "")
        for t in {id(t): t for t in [o, *twins]}.values():  # a page of the next village may give the TNRERA number of the same development
            t.rera_no = t.rera_no or reg
            t.same_as = "" if t.rera_no else _same_cmda(db, t)
    return {"found": len(found), "new": sum(not o.rera_no for o in mine)}


def _same_cmda(db: Session, o: OtherLayout) -> str:
    """The CMDA approval of a development found on the websites: the same number, the same survey numbers, or as the only one of its village
    the same number of plots. That approval then gets the name."""
    rows = [c for c in db.query(OtherLayout).filter(OtherLayout.source == "cmda", OtherLayout.rera_no == "", OtherLayout.inside.is_(False),
                                                     OtherLayout.read_at.isnot(None)).all()
            if sound(village_key(c.village)) == sound(village_key(o.village))]
    digits = re.search(r"\b(\d{1,4}\s*/\s*20\d\d)\b", o.no or "")
    nos = _numbers(o.survey_numbers)
    hit = [c for c in rows if digits and c.no == re.sub(r"\s", "", digits[1])] or [c for c in rows if nos & _numbers(c.survey_numbers)]
    if not hit and o.plots and o.plots >= 12:
        hit = [c for c in rows if c.plots == o.plots]
    if len(hit) != 1 or hit[0].name and hit[0].name != o.name:
        return ""
    hit[0].name, hit[0].developer, hit[0].seen = o.name, hit[0].developer or o.developer, o.seen
    hit[0].urls, hit[0].price, hit[0].price_url = list(o.urls or []), o.price, o.price_url
    return hit[0].key


# ---------------------------------------------------------------- which ones are near a land
def label(o: OtherLayout) -> str:
    """'Senthil Garden', or 'CMDA layout 20/2024, Malayambakkam' when nobody gave it a name."""
    m = re.search(r"(\d+/\d{4})$", o.no or "")  # 'CMDA/PP/LAYOUT-1/0355/2025' -> '0355/2025'
    return o.name or f"CMDA layout {m[1] if m else o.no}, {o.village}"[:200]


def nearby(db: Session, lat: float, lon: float, radius_km: float, s: dict[str, Any]) -> list[tuple[float, OtherLayout]]:
    """Every known layout around a point that is not on TNRERA's list, nearest first. The distance is about right, see `about_km`."""
    first, least = int(s["nearby.from_year"]), int(s["nearby.min_plots"])
    rows = db.query(OtherLayout).filter(OtherLayout.rera_no == "", OtherLayout.same_as == "", OtherLayout.inside.is_(False), OtherLayout.read_at.isnot(None),
                                        OtherLayout.lat.isnot(None), OtherLayout.lon.isnot(None),
                                        or_(OtherLayout.year.is_(None), OtherLayout.year >= first), or_(OtherLayout.plots.is_(None), OtherLayout.plots >= least),
                                        OtherLayout.lat.between(lat - radius_km / 110, lat + radius_km / 110)).all()
    out = [(round(tnrera.haversine_km(lat, lon, o.lat, o.lon), 2), o) for o in rows]
    return sorted((x for x in out if x[0] <= radius_km), key=lambda x: (x[0], -(x[1].seen or 0), not x[1].plots, not x[1].developer, x[1].key))


def pick(rows: list[tuple[float, OtherLayout]], most: int) -> list[tuple[float, OtherLayout]]:
    """The ones that join an analysis. The two kinds take turns, a named one first: only those have a price on the websites, and only the
    others have survey numbers for an EC. Two names for one development ('Lotus Garden' and 'Lotus Garden Phase 2') count once."""
    named, plain_ = [], [x for x in rows if not x[1].name]
    for x in sorted(rows, key=lambda x: not (x[1].price and x[0] <= PRICED_KM)):  # one with a price on the websites goes before one without
        if x[1].name and (x[1].about_km or 0) < UNSURE_KM and not any(tnrera.similarity(x[1].name, y.name) >= 0.9 for _, y in named):
            named.append(x)
    out: list[tuple[float, OtherLayout]] = []
    while len(out) < most and (named or plain_):
        for kind in (named, plain_):
            if kind and len(out) < most:
                out.append(kind.pop(0))
    return sorted(out, key=lambda x: x[0])


def villages_near(db: Session, lat: float, lon: float, s: dict[str, Any], limit: int = 4, within_km: float = 4.0) -> list[dict[str, Any]]:
    """The villages around a point, nearest first, from TNRERA's layouts there."""
    from . import area_prices
    rows, _ = tnrera.pick(db, lat, lon, within_km, s)
    return area_prices.places_near([_Near(p, d) for d, p in rows], limit=limit)


class _Near:
    def __init__(self, p: ReraProject, km: float) -> None:
        self.village, self.taluk, self.district, self.distance_km = p.village, p.taluk, p.district, km


# ---------------------------------------------------------------- searching a village, and adding a layout to an analysis
_village_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


def search_village(v: dict[str, Any], provider: str, model: str, days: float, places: Callable[[], Places] | None = None) -> dict[str, int] | None:
    """Searches the websites for the layouts of one village and keeps them. None = it was searched less than `days` ago. Two leads that
    need the same village at the same moment share one search."""
    key = f"{sound(village_key(v['village']))}:{sound(v['taluk'])}"[:200]
    with _village_locks[key]:
        with session_scope() as db:
            last = db.get(VillageSearch, key)
            if last is not None and (now() - last.at).total_seconds() < days * 86400:
                return None
        found = web_layouts.find(v["village"], v["taluk"], v["district"], provider, model)
        lists = places() if places else None
        with session_scope() as db:
            r = save_found(db, v["village"], v["taluk"], v["district"], found, lists)
            db.merge(VillageSearch(key=key, village=v["village"], found=len(found), at=now()))
        return r


def new_layout(aid: str, km: float, o: OtherLayout) -> Layout:
    lay = Layout(analysis_id=aid, sort=0, role="peer", source=o.source, other_key=o.key, distance_km=km, project_name=label(o), developer=o.developer or "",
                 village=o.village or "", taluk=o.taluk or "", district=o.district or "", lat=o.lat, lon=o.lon, survey_numbers=list(o.survey_numbers or []),
                 launched_units=o.plots, launch_date=o.approved or (date(o.year, 1, 1) if o.source == "cmda" and o.year else None))
    lay.provenance = {k: {"source": "cmda" if o.source == "cmda" else "found", "url": o.url} for k in ("project_name", "developer", "village", "taluk", "district", "lat", "lon", "survey_numbers",
                                                                      "launched_units", "launch_date") if getattr(lay, k)}
    if o.price:
        lay.current_bsp = o.price
        lay.provenance["current_bsp"] = {"source": "web", "url": o.price_url, "confidence": 0.6}
    lay.provenance["lat"]["about_km"] = o.about_km or 2.0
    if lay.launch_date and not o.approved:
        lay.provenance["launch_date"]["year_only"] = True  # the EC is searched from its first day on; the page shows the year
    lay.notes = f"Not in TNRERA. {'Approved by CMDA, No. ' + o.no if o.source == 'cmda' else 'Found on websites'}. Its place on the map is about right (within about {o.about_km or 2:g} km)."
    return lay


def nameless(lay: Layout) -> bool:
    """Known by CMDA's number only: no website can be asked about it."""
    return lay.source == "cmda" and lay.project_name.startswith("CMDA layout ")


def order_by_distance(lays: list[Layout]) -> None:
    """The subject land first, then the layouts from the nearest to the farthest (those without a location last)."""
    for i, l in enumerate(sorted(lays, key=lambda l: (l.role != "subject", l.distance_km is None, l.distance_km or 0.0, l.sort or 0))):
        l.sort = i
