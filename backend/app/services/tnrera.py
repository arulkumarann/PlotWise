"""TNRERA registered-layout list: scrape into the DB, then search locally (name / radius).

TNRERA keeps the years in two places: 2024 onwards in a searchable list, 2023 and older as plain pages (`OLD_URL`) written by hand in
another format, with map locations as degrees, minutes and seconds."""
from __future__ import annotations

import html
import math
import re
import statistics
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Any, Callable, Collection, Iterable

from sqlalchemy.orm import Session

from ..models import ReraProject
from .browser import browser_session

LIST_URL = "https://rera.tn.gov.in/registered-layout/tn"
OLD_URL = "https://www.rera.tn.gov.in/cms/reg_projects_tamilnadu/Normal_Layout/{year}.php"
FIRST_YEAR = 2020  # the client counts layouts registered from this year
OLD_YEARS = (2020, 2021, 2022, 2023)  # the plain pages; they no longer change, so they are read once


# ---------------------------------------------------------------- parsing (pure)
def dms_to_deg(raw: str | None) -> float | None:
    """TNRERA prints either decimal degrees ('12.774072') or compact DDMMSS.s ('123730.5')."""
    if not raw:
        return None
    m = re.fullmatch(r"\s*(\d+)(\.\d+)?\s*", raw)
    if not m:
        return None
    if float(raw) < 1000:  # already decimal degrees
        return round(float(raw), 6)
    ip, frac = m.group(1), m.group(2) or ""
    if len(ip) < 5:
        return None
    deg, mins, sec = int(ip[:-4]), int(ip[-4:-2]), float(ip[-2:] + frac)
    if mins >= 60 or sec >= 60:
        return None
    return round(deg + mins / 60 + sec / 3600, 6)


def norm_name(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\b(phase|ph)\s*[-:]?\s*[ivx\d]+\b", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())



# 'New Survey No.', 'R.S.Nos.', 'T.S.No:' ... in front of a survey number, with or without spaces
_NUMBER_WORDS = re.compile(r"^(?:old|new|town|re|survey|sy|numbers?|nos?|[srtfn]\s*\.|s\s*f|[rt]\s*s|s|[\s.:,&\-\u2013\u2014\u2019'(])+(?=\d)", re.I)


def survey_token(t: str) -> str:
    """'R.S.Nos.289/2A1A' -> '289/2A1A': the number without the words before it."""
    t = re.sub(r"^.*?(?:\bs|survey|s\.?\s*f\.?)\.?\s*(?:nos?|numbers?)\s*[.:\-]*\s*(?=\d)", "", t or "", flags=re.I)  # 'comprisedinSurveyNo:592/2'
    return _NUMBER_WORDS.sub("", t)


# ---- town survey: inside a city the land has a new number, "T.S.No.91/3", besides the old one, "Old S.No.56/2pt"
TOWN = "T.S. "  # put in front of a town survey number in a list of survey numbers, so the two kinds are never mixed up
_TOWN_LABEL = re.compile(r"(?<![A-Za-z])(?P<old>old\s+)?(?:T\s*\.?\s*S\s*\.?\s*(?:F\s*\.?\s*)?|Town\s+Survey\s*)(?:Nos?\b|Numbers?\b)?[\s.:\-\u2013]*(?=\d)", re.I)
_LAND_LABEL = re.compile(r"(?<![A-Za-z])(?:[RO]\s*\.?\s*)?(?:S\s*\.?\s*(?:F\s*\.?\s*)?|Survey\s*)(?:Nos?\b|Numbers?\b)[\s.:\-\u2013]*(?=\d)", re.I)
_LAND_NO = re.compile(r"(\d+[A-Z0-9]*)(?:\s*/\s*([A-Z0-9]+))?\s*(?:\(\s*(?:part|pt)\.?\s*\)|(?:part|pt)(?![A-Z])\.?)?", re.I)
_LIST_GAP = re.compile(r"(?:[\s,;&.]|and\b)*(?:\([^()]*\)?(?:[\s,;&.]|and\b)*)?", re.I)


def _number_list(text: str, at: int) -> tuple[list[str], int]:
    """The numbers written one after another from `at`: '91/3 & 91/4, Block No.32' -> (['91/3', '91/4'], where the list ends). A remark
    in brackets between two of them, such as the old number, is stepped over."""
    out: list[str] = []
    end = at
    while m := _LAND_NO.match(text, _LIST_GAP.match(text, end).end() if out else end):
        no, part = (re.sub(r"(?:PART|PT)$", "", (g or "").upper()) for g in m.groups())
        if not re.fullmatch(r"\d+[A-Z]?|\d{1,2}(?:[A-Z]\d+)*[A-Z]?", no):
            break  # '4th Cross Street'
        ok = bool(re.fullmatch(r"[A-Z]?\d*(?:[A-Z]\d+)*[A-Z]{0,2}", part))
        out.append(f"{no}/{part}" if part and ok else no)
        end = m.end()
        if not ok:
            break  # '12 / Village'
    return out, end


def town_surveys(details: str) -> tuple[list[str], list[str]]:
    """(town survey numbers, the other survey numbers) of a registration; ([], []) when it has no town survey number.

    '... Comprised in Old S.No.56/2pt, 57/2pt & 60pt, T.S.No.91/3 & 91/4, Block No.32' -> (['91/3', '91/4'], ['56/2', '57/2', '60'])."""
    labels = list(_TOWN_LABEL.finditer(details or ""))
    found = [(bool(m.group("old")), nos) for m in labels if (nos := _number_list(details, m.end())[0])]
    if not found:
        return [], []
    if not all(old for old, _ in found):
        found = [f for f in found if not f[0]]  # an old and a new town survey number: the new one is the land's number today
    town = [t for _, nos in found for t in full_numbers(nos)[0]]
    land = [m for m in _LAND_LABEL.finditer(details) if not any(t.start() <= m.start() < t.end() for t in labels)]
    other = [n for m in land for n in full_numbers(_number_list(details, m.end())[0])[0]]
    return list(dict.fromkeys(town)), list(dict.fromkeys(other))


def unsure_town_numbers(details: str) -> list[str]:
    """The town survey numbers that can be read in two ways: in '6/2, 10' the 10 may be 6/10 or T.S. No. 10."""
    return list(dict.fromkeys(n for m in _TOWN_LABEL.finditer(details or "") for n in full_numbers(_number_list(details, m.end())[0])[1]))


def full_numbers(tokens: Iterable[str]) -> tuple[list[str], list[str]]:
    """Every number of a list in full, and the ones that can be read in two ways.

    After '12/1', a '2' is 12/2 and '1A3' is 12/1A3. A plain number above the survey number is a survey of its own when it is nearer to
    that number than to the last part: '57/2, 60' -> 57/2 and survey 60, but '2/3, 4' -> 2/3 and 2/4. When both are about as near, as in
    '6/2, 10', it is a guess: those are the second list."""
    out: list[str] = []
    unsure: list[str] = []
    base = part = ""
    for raw in tokens:
        t = survey_token(raw).upper().strip("() ").split("(")[0]  # '18(OLDS.NO.157/5C' is 18: what follows is a remark
        if not t[:1].isdigit() and not re.match(r"BLOCK|WARD|PLOT|DOOR|PHASE", t):
            t = re.sub(r"^\D+(?=\d+[A-Z]?/)", "", t)  # 'IN.NO.450/2B2A'
        t = re.sub(r"[/.\s]*(?:PART|PT)\.?$", "", t)
        m = re.match(r"(\d+[A-Z]?)/(\w+)", t)
        if m:
            base, part = m.group(1), m.group(2)
            out.append(f"{base}/{part}")
            continue
        m = re.match(r"\d+(?!ST|ND|RD|TH)[A-Z]?\w*", t)
        if not m:
            continue  # 'BLOCKNO.32', '4THCROSSSTREET'
        t = m.group(0)
        if base and not t.isdigit() and re.match(r"\d{1,2}[A-Z]", t):
            part = t
        elif base and t.isdigit() and int(t) < 100:
            n, survey, last = int(t), int(base.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")), int(re.match(r"\d*", part).group(0) or 0)
            far, near = abs(n - last), n - survey
            listed = f"{base}/{t}" in out
            if near > 0 and not listed and max(far, near) < 3 * min(far, near):
                unsure.append(t)
            if near > 0 and (far > near or listed):
                base = part = ""
            else:
                part = t
        else:
            base = part = ""
        out.append(f"{base}/{t}" if base else t)
    return out, unsure


_SURVEY_PREFIX = re.compile(r"^\s*(?:(?:S\.?\s*F\.?|S\.?|Survey)\s*\.?\s*(?:Nos?|no)\.?\s*[:.\-]?\s*)+", re.I)
_PLACE_CUT = re.compile(r"\s+(?:Town\s+Panchayat|Panchayat|Village|Municipality|Corporation)\b|/|\(", re.I)


# what stands where the village is expected when the description names the ward and block first: 'of Ward - D, Block No.2 of Tambaram Village'
_NOT_A_VILLAGE = re.compile(r"^.{0,2}$|\d|\b(?:old|new|ward|word|block|[trs]\s*\.?\s*s)\b", re.I)
_VILLAGE_NAMED = re.compile(r"(?:,|(?<![A-Za-z])(?:of|at)\b|[\d)]\s|[\u2013\u2014-])\s*(?:\d{1,3}\s*\.\s*)?([A-Za-z][A-Za-z.'\"\u201c\u201d ]{2,50}?)\s*(?:/?\s*(?:Town\s+)?Panchayat\s*)?[/ ]\s*(?:Village|Municipality|Corporation|Town(?!\s+(?:Survey|Panchayat)))\b", re.I)


def town_village(details: str) -> str:
    """The village (else the town) a city registration names, past its ward and block; '' when none is named."""
    named: dict[str, list[str]] = {}
    for m in _VILLAGE_NAMED.finditer(details or "", max(0, (details or "").lower().find("compris"))):
        name = re.split(r"\b(?:of|at)\b", m.group(1), flags=re.I)[-1].strip(" .'")
        if not _NOT_A_VILLAGE.search(name):
            named.setdefault(m.group(0).split()[-1].lower().strip("/"), []).append(name)
    return next((named[k][0] for k in ("village", "town", "municipality", "corporation") if named.get(k)), "")


def _parse_place(details: str) -> tuple[list[str], str, str, str]:
    """Pull survey numbers, village, taluk and district out of the free-text project description.

    Seen in the wild: '... comprised in S.Nos 1/2A, 3 of Karanai Panchayat/Village, Thiruporur Taluk, X District'
    and '... comprised in S.F.Nos: 12/1E, 13/2A – Nerkundram Village,Anambakkam Panchayat – Uthiramerur Taluk, Y District'.
    """
    m = (re.search(r"compris(?:ed|ing)\s+(?:in\s+)?(?=\D{0,40}\d)(.+)$", details, re.I)
         or re.search(r"\b((?:(?:Old|New|Town|Re)[\s.]*)?(?:Survey|(?:[RT]\s*\.?\s*)?S\s*\.?\s*(?:F\s*\.?)?)\s*Nos?\s*[.:]?\s*\d.+)$", details, re.I))
    if not m:
        return [], "", "", ""
    body = m.group(1)
    split = re.split(r"\s*\b(?:of|at)\s+(?=[A-Za-z'\u2018\u201c\"])|\s+[\u2013\u2014-]\s+(?=[A-Za-z])|,\s*(?=[A-Za-z][A-Za-z .]*\bVillage\b)", body, maxsplit=1)
    s = split[0]
    place = split[1] if len(split) > 1 else ""
    for _ in range(3):
        s2 = _SURVEY_PREFIX.sub("", s)
        if s2 == s:
            break
        s = s2
    town, other = town_surveys(details)
    if town:
        surveys = [TOWN + t for t in town] + other
    else:
        surveys = [t.strip(" .&") for t in re.split(r"[,;&]|\band\b", s) if re.search(r"\d", t)]
        surveys = [u for t in surveys if (u := survey_token(re.sub(r"\s+", "", t)))]
    parts = [p.strip() for p in place.split(",") if p.strip()]
    village = _PLACE_CUT.split(parts[0])[0].strip(" .") if parts else ""
    if town and _NOT_A_VILLAGE.search(village):
        village = town_village(details)
    taluk = district = ""
    for p in parts[1:]:
        if not taluk and re.search(r"\bTaluk", p, re.I):
            seg = re.split(r"\s+[\u2013\u2014-]\s+", p)[-1]  # 'Anambakkam Panchayat – Uthiramerur Panchayat Union/Taluk'
            taluk = re.split(r"\s+(?:Panchayat|Taluk)|/", seg, flags=re.I)[0].strip(" .")
        if not district and re.search(r"\bDistrict", p, re.I):
            district = re.sub(r"\s*District.*$", "", p, flags=re.I)
            district = re.sub(r"^.*\bTaluk\b\s*(?:&|and\b)?\s*(?=\S)|\s*(?:&|\band)\s*$", "", district, flags=re.I).strip(" .&")  # 'Karur Taluk & District'
    return surveys, village, taluk, district


def base_surveys(tokens: list[str]) -> list[str]:
    """['192/1A','2','4','193/1','1007'] -> ['192','193','1007']: small numbers after a slash token are more sub-divisions of the same
    survey, with or without a letter: ['996/1A2','1A3','1B','2'] is all survey 996, not survey 1 or 2. See full_numbers."""
    return list(dict.fromkeys(re.match(r"\d+", n).group(0) for n in full_numbers(tokens)[0]))


def is_town(token: str) -> bool:
    """Is this a town survey number: 'T.S. 91/3', however a person types it ('TS No.91/3', 'Town Survey 91/3')?"""
    return bool(_TOWN_LABEL.match((token or "").strip()))


def search_surveys(tokens: list[str]) -> list[str]:
    """What to ask the portal for. In a city the town survey number is the survey number, so only those are searched and with the part after
    the slash ('91/3'); the old numbers of the same land would bring in everyone else on them. Elsewhere, whole survey numbers."""
    town = [t for t in tokens or [] if is_town(t)]
    return list(dict.fromkeys(full_numbers(town)[0])) if town else base_surveys(list(tokens or []))


def plots_in(details: str) -> int | None:
    """How many plots a registration is for: 'Total 109 Plots', 'with 86 Regular Plots + 23 EWS Plots', 'Total No. of Plots - 202'."""
    t = " ".join((details or "").split())
    for rx in (r"\bwith\s+(\d+)\s+Plots?\b(?!\s*\+\s*\d+\s+EWS)", r"\btotal(?:ly)?\s*(?:no\.?\s*of\s*)?(?:plots?)?\s*[-:\u2013]?\s*(\d+)\s*(?:nos?\.?\s*of\s*)?(?:plots?\b|\)|$)",
               r"\btotal\s*(?:no\.?\s*of\s*)?plots?\s*[-:\u2013]?\s*(\d+)"):
        m = re.search(rx, t, re.I)
        if m:
            return int(m.group(1)) or None
    parts = [int(n) for n in re.findall(r"\b(\d+)\s+(?:Regular|EWS|Residential|LIG|Unsold)\s+Plots?\b", t, re.I)]
    parts = parts or [int(n) for n in re.findall(r"\bPlots?\s*[-:\u2013]\s*(\d+)\b(?!\s*,)", t, re.I)][:2]
    if parts:
        return sum(parts) or None
    m = re.search(r"\b(\d+)\s+(?:house\s+sites|Plots?)\b", t, re.I)
    return (int(m.group(1)) or None) if m else None


def parse_rera_row(cells: list[str]) -> dict[str, Any] | None:
    if len(cells) < 5:
        return None
    reg_cell = cells[1]
    m = re.search(r"(?:TNRERA|TN)/[\w/]+", reg_cell)
    if not m:
        return None
    reg_no = m.group(0)
    d = re.search(r"dated\s+(\d{2})-(\d{2})-(\d{4})", reg_cell)
    reg_date = date(int(d.group(3)), int(d.group(2)), int(d.group(1))) if d else None
    details = " ".join(cells[3].split())
    name = ""
    nm = re.search(r"Project Name:\s*(.+?)(?:\s+Registration for|$)", details)
    if nm:
        name = nm.group(1).strip(" .")
    pm = re.search(r"with\s+(\d+)\s+Plots?", details, re.I)
    plots = int(pm.group(1)) if pm else plots_in(details)
    surveys, village, taluk, district = _parse_place(details)
    other = " ".join(cells[6].split()) if len(cells) > 6 else ""
    lat = lon = None
    lm = re.search(r"Latitude\s*-?\s*([\d.]+)", other)
    om = re.search(r"Longitude\s*-?\s*([\d.]+)", other)
    if lm:
        lat = dms_to_deg(lm.group(1))
    if om:
        lon = dms_to_deg(om.group(1))
    comp_raw = cells[5].strip() if len(cells) > 5 else ""
    completion = None
    cd = re.search(r"(\d{2})[-/](\d{2})[-/](\d{4})", comp_raw)
    if cd:
        try:
            completion = date(int(cd.group(3)), int(cd.group(2)), int(cd.group(1)))
        except ValueError:
            completion = None
    status = (cells[8].strip() if len(cells) > 8 else "") or (comp_raw if not cd else "")
    return {
        "reg_no": reg_no,
        "reg_date": reg_date,
        "year": reg_date.year if reg_date else None,
        "promoter": " ".join(cells[2].split()),
        "project_name": name,
        "name_norm": norm_name(name),
        "plots": plots,
        "survey_numbers": surveys,
        "village": village,
        "taluk": taluk,
        "district": district,
        "lat": lat,
        "lon": lon,
        "status": status,
        "completion_date": completion,
        "description": details[:1200],
    }


# ---------------------------------------------------------------- the plain pages of 2020 to 2023
_DEG = r"(\d{1,2})\s*[\u00b0\u00ba.]\s*-?\s*(\d{1,2})\s*[\u2019\u2018\u2032'`\u201d\"]"
_DMS = re.compile(_DEG + r"\s*(\d{1,2}(?:\.\d+)?)")
_LATLON = re.compile(r"Lat\w*\s*[-:\u2013]?\s*(.{4,40}?)[;,]?\s*Long?\w*\s*[-:\u2013]?\s*(.{4,40})", re.I)


def old_location(text: str) -> list[tuple[float, float]]:
    """What a hand-typed location may mean, likeliest first; [] when it is missing or too rough to place a layout.

    '12\u00b040\u201955.6\u201dN' is degrees, minutes, seconds. Many were typed as a decimal number with the same marks: '12\u00ba86\u201986.2\u201d' can only
    be 12.86862, while '13\u00b008\u201915.1\u201d' can be either, so both are returned. Degrees and minutes alone ('13\u00b06\u2019') are up to 2 km off: left out."""
    m = _LATLON.search(text or "")
    if not m:
        return []
    plain = [re.match(r"\s*(\d{1,2}\.\d{4,})", g) for g in m.groups()]
    if all(plain):
        return [(round(float(plain[0].group(1)), 6), round(float(plain[1].group(1)), 6))]
    parts = [_DMS.match(g.strip()) for g in m.groups()]
    if not all(parts):
        return []
    out = []
    if all(int(p.group(2)) < 60 and float(p.group(3)) < 60 for p in parts):
        out.append(tuple(round(int(p.group(1)) + int(p.group(2)) / 60 + float(p.group(3)) / 3600, 6) for p in parts))
    if all(len(p.group(2)) == 2 and len(p.group(3).split(".")[0]) == 2 for p in parts):
        out.append(tuple(round(float(f"{p.group(1)}.{p.group(2)}{p.group(3).replace('.', '')}"), 6) for p in parts))
    return out


def parse_old_row(cells: list[str]) -> dict[str, Any] | None:
    """One line of a 2020-2023 page, in the same shape as parse_rera_row, plus `places` (the possible locations) and `replaces`
    (an earlier registration this one revises)."""
    if len(cells) < 5:
        return None
    reg_cell, details = cells[1], " ".join(cells[3].split())
    m = re.search(r"(?:TNRERA|TN)/[\w/]+", reg_cell)
    d = re.search(r"dated\s+(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", reg_cell)
    if not m or not d:
        return None
    try:
        reg_date = date(int(d.group(3)), int(d.group(2)), int(d.group(1)))
    except ValueError:
        return None
    nm = (re.search(r"Project\s+Name\s*[:-]?\s*[\u201c\u201d\u2018\"']+\s*(.+?)\s*[\u201c\u201d\"]", details, re.I)
          or re.search(r"Project\s+Name\s*[:-]?\s*(.+?)\s+[-\u2013]\s+(?=Regist|Regular|Layout|Sub|Group)", details, re.I))
    name = nm.group(1).strip(" .,\u2018\u2019\u201c\u201d\"'") if nm else ""
    surveys, village, taluk, district = _parse_place(details)
    done = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", cells[5] if len(cells) > 5 else "")
    completion = None
    if done:
        try:
            completion = date(int(done.group(3)), int(done.group(2)), int(done.group(1)))
        except ValueError:
            pass
    earlier = re.search(r"earlier\s+Registration.*?((?:TNRERA|TN)/[\w/]+)", reg_cell, re.I)
    tail = " ".join(cells[5:])
    return {
        "reg_no": m.group(0), "reg_date": reg_date, "year": reg_date.year, "promoter": " ".join(cells[2].split()),
        "project_name": name[:300], "name_norm": norm_name(name)[:300], "plots": plots_in(details), "survey_numbers": surveys,
        "village": village[:160], "taluk": taluk[:160], "district": district[:160], "lat": None, "lon": None,
        "status": "Completed" if re.search(r"\bCompleted\b", tail) else "", "completion_date": completion, "description": details[:1200],
        "places": old_location(" ".join(cells[6:])), "replaces": earlier.group(1) if earlier else "",
    }


def _cells(row: str) -> list[str]:
    text = lambda c: html.unescape(" ".join(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<!--.*?-->", " ", c)).split()))  # noqa: E731
    return [text(c) for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", row)]


def parse_old_page(page: str) -> list[dict[str, Any]]:
    """Every registration of one plain page. `replaces` names an older one it revises (fetch_old_years drops those)."""
    rows = {p["reg_no"]: p for r in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", page) if (p := parse_old_row(_cells(r)))}
    return list(rows.values())


def settle_places(rows: list[dict[str, Any]], known: list[tuple[str, str, str, float, float]]) -> list[dict[str, Any]]:
    """Pick each old layout's location. Where the typed number can be read in two ways, the reading nearer to the other layouts of the
    same village (else taluk, district) wins; `known` = (village, taluk, district, lat, lon) of layouts whose location is certain."""
    points = [("", la, lo, _place_keys(v, t, d)) for v, t, d, la, lo in known]
    points += [("", *r["places"][0], _place_keys(r["village"], r["taluk"], r["district"])) for r in rows if len(r["places"]) == 1 and _in_state(*r["places"][0])]
    middle = _middles(points)
    for r in rows:
        places = [p for p in r.pop("places") if _in_state(*p)]
        if not places:
            continue
        keys = _place_keys(r["village"], r["taluk"], r["district"])
        m = next((middle[(lv, keys[lv])] for lv, _, _ in _PLACE_LIMITS if (lv, keys[lv]) in middle), None)
        r["lat"], r["lon"] = min(places, key=lambda p: haversine_km(*p, *m)) if m else places[0]
    return rows


def fetch_old_years(years: Collection[int], known: list[tuple[str, str, str, float, float]], progress: Callable[[str], None] | None = None) -> list[dict[str, Any]]:
    import httpx

    say, rows = progress or (lambda _m: None), []
    for y in sorted(years):
        say(f"Reading year {y}")
        r = httpx.get(OLD_URL.format(year=y), timeout=120, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        try:
            page = r.content.decode("utf-8")
        except UnicodeDecodeError:
            page = r.content.decode("cp1252", "replace")
        got = parse_old_page(page)
        if not got:
            raise RuntimeError(f"TNRERA's page for {y} has no layouts in it")
        say(f"Year {y}: {len(got)} layouts")
        rows += got
    gone = {r["replaces"] for r in rows if r["replaces"]}
    rows = [r for r in rows if r["reg_no"] not in gone]
    for r in rows:
        r.pop("replaces")
    return settle_places(rows, known)


# ---------------------------------------------------------------- scraping
def _wait_all_rows(page, timeout_s: int = 90) -> None:
    """Wait until the DataTable shows every row ('Showing 1 to N of N entries')."""
    import time

    end = time.time() + timeout_s
    while time.time() < end:
        info = page.evaluate("(document.querySelector('#example1_info')||{}).innerText||''")
        m = re.search(r"Showing\s+1\s+to\s+([\d,]+)\s+of\s+([\d,]+)", info)
        rows = page.evaluate("document.querySelectorAll('#example1 tbody tr').length")
        if m and m.group(1) == m.group(2) and rows >= int(m.group(2).replace(",", "")):
            return
        page.wait_for_timeout(700)


def scrape_rera(progress: Callable[[str], None] | None = None, headless: bool = True, years: list[str] | None = None) -> list[dict[str, Any]]:
    say = progress or (lambda _m: None)
    rows_out: dict[str, dict[str, Any]] = {}
    with browser_session(headless=headless, viewport=(1500, 1000)) as (_b, _c, page):
        say("Opening TNRERA registered layouts")
        page.goto(LIST_URL, wait_until="networkidle", timeout=90000)
        page.wait_for_selector("#example1", timeout=60000)
        opts = page.eval_on_selector("select[name=year]", "s=>[...s.options].map(o=>o.value)")
        for y in years or opts:
            say(f"Reading year {y}")
            page.goto(f"{LIST_URL}?year={y}", wait_until="networkidle", timeout=90000)
            page.wait_for_selector("#example1", timeout=60000)
            try:
                page.select_option("select[name=example1_length]", "-1")
            except Exception:  # noqa: BLE001
                pass
            _wait_all_rows(page)
            cells = page.evaluate(
                "[...document.querySelectorAll('#example1 tbody tr')].map(r=>[...r.cells].map(c=>c.innerText.trim()))"
            )
            n = 0
            for c in cells:
                p = parse_rera_row(c)
                if p:
                    rows_out[p["reg_no"]] = p
                    n += 1
            say(f"Year {y}: {n} layouts")
    return list(rows_out.values())


def upsert_rera(db: Session, rows: list[dict[str, Any]]) -> int:
    existing = {r.reg_no for r in db.query(ReraProject.reg_no).all()}
    for r in rows:
        if r["reg_no"] in existing:
            obj = db.get(ReraProject, r["reg_no"])
            for k, v in r.items():
                setattr(obj, k, v)
        else:
            db.add(ReraProject(**r))
    db.commit()
    return len(rows)


def refresh_town_rows(db: Session) -> int:
    """City registrations saved before town survey numbers were told apart: read their survey numbers and village again from the saved
    description. Returns how many changed; rows whose description was cut short are left for the next TNRERA sync."""
    n = 0
    for p in db.query(ReraProject).filter(ReraProject.description.ilike("%t%s%n%")).all():
        text = p.description or ""
        if len(text) >= 1200 or not _TOWN_LABEL.search(text):
            continue
        surveys, village, _, _ = _parse_place(text)
        if not any(map(is_town, surveys)):
            continue
        village = village if village and _NOT_A_VILLAGE.search(p.village or "") else p.village
        if surveys != list(p.survey_numbers or []) or village != p.village:
            p.survey_numbers, p.village = surveys, village
            n += 1
    return n


def city_numbers(db: Session, lay: Any) -> bool:
    """A layout made before town survey numbers were told apart gets them from its registration, and the right village. What a person
    typed stays: that is when it holds a number the registration does not have."""
    p = db.get(ReraProject, lay.rera_no) if lay.rera_no else None
    if p is None or not any(map(is_town, p.survey_numbers or [])) or any(map(is_town, lay.survey_numbers or [])):
        return False
    known = set(full_numbers(p.survey_numbers)[0])
    known |= {n.split("/")[0] for n in known}
    if any(n not in known and n.split("/")[0] not in known for n in full_numbers(lay.survey_numbers or [])[0]):
        return False
    lay.survey_numbers = list(p.survey_numbers)
    if p.village and _NOT_A_VILLAGE.search(lay.village or ""):
        lay.village = p.village
    return True


# ---------------------------------------------------------------- local search
def similarity(a: str, b: str) -> float:
    a, b = norm_name(a), norm_name(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    if ta and tb:
        overlap = len(ta & tb) / min(len(ta), len(tb))
        if a in b or b in a:
            r = max(r, 0.9)
        r = max(r, 0.5 * r + 0.5 * overlap * (0.9 if overlap < 1 else 1.0))
    return round(r, 3)


def find_by_name(db: Session, name: str, limit: int = 8, min_score: float = 0.55, hint_village: str = "") -> list[tuple[float, ReraProject]]:
    q = norm_name(name)
    if not q:
        return []
    toks = q.split()
    # cheap SQL pre-filter on the longest token, then score in Python
    anchor = max(toks, key=len)
    cands = db.query(ReraProject).filter(ReraProject.name_norm.contains(anchor)).limit(500).all()
    scored = []
    for p in cands:
        s = similarity(name, p.project_name)
        if hint_village and p.village and hint_village.lower() in p.village.lower():
            s = min(1.0, s + 0.05)
        if s >= min_score:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return scored[:limit]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _place_key(name: str) -> str:
    return re.sub(r"[^a-z]", "", re.sub(r"\b(?:village|panchayat|taluk|district|town)\b", "", (name or "").lower()))


# How far a layout may be from the middle of the other layouts of its own place, and how many of them are needed to say so.
# Measured on the real list: 90% of layouts are within 4 km (village), 17 km (taluk) and 45 km (district) of that middle.
_PLACE_LIMITS = (("village", 4, 10.0), ("taluk", 8, 30.0), ("district", 8, 80.0))


def _place_keys(village: str, taluk: str, district: str) -> dict[str, tuple[str, ...]]:
    v, t, d = _place_key(village), _place_key(taluk), _place_key(district)
    return {"village": (v, t) if v and t else (), "taluk": (t, d) if t else (), "district": (d,) if d else ()}


def _in_state(lat: float, lon: float) -> bool:
    return 8.0 <= lat <= 13.7 and 76.0 <= lon <= 80.5


def _middles(points: list[tuple[str, float, float, dict[str, tuple[str, ...]]]]) -> dict[tuple[str, tuple[str, ...]], tuple[float, float]]:
    """Where each village, taluk and district is, from its layouts: only when enough of them agree."""
    middle: dict[tuple[str, tuple[str, ...]], tuple[float, float]] = {}
    for level, least, limit in _PLACE_LIMITS:
        groups: dict[tuple[str, ...], list[tuple[float, float]]] = {}
        for _, lat, lon, keys in points:
            if keys[level]:
                groups.setdefault(keys[level], []).append((lat, lon))
        for k, pts in groups.items():
            if len(pts) < least:
                continue
            m = (statistics.median(p[0] for p in pts), statistics.median(p[1] for p in pts))
            if sum(haversine_km(*p, *m) <= limit for p in pts) * 2 > len(pts):  # most of them must agree on where the place is
                middle[(level, k)] = m
    return middle


def wrong_locations(db: Session) -> set[str]:
    """Registrations whose map location on TNRERA cannot be right: outside Tamil Nadu, a rough number such as 11.0, 77.0, or far from the
    other layouts of the same village (else taluk, else district). A layout with nothing to compare it with is not called wrong."""
    rows = (db.query(ReraProject.reg_no, ReraProject.lat, ReraProject.lon, ReraProject.village, ReraProject.taluk, ReraProject.district)
            .filter(ReraProject.lat.isnot(None), ReraProject.lon.isnot(None)).all())
    wrong: set[str] = set()
    good: list[tuple[str, float, float, dict[str, tuple[str, ...]]]] = []
    for reg, lat, lon, village, taluk, district in rows:
        rough = all(abs(v * 10 - round(v * 10)) < 1e-6 for v in (lat, lon))
        if rough or not _in_state(lat, lon):
            wrong.add(reg)
            continue
        good.append((reg, lat, lon, _place_keys(village, taluk, district)))
    middle = _middles(good)
    for reg, lat, lon, keys in good:
        for level, _, limit in _PLACE_LIMITS:  # the closest place that can be compared decides
            m = middle.get((level, keys[level]))
            if m:
                if haversine_km(lat, lon, *m) > limit:
                    wrong.add(reg)
                break
    return wrong


def nearby(db: Session, lat: float, lon: float, radius_km: float, limit: int = 200, skip: Collection[str] = ()) -> list[tuple[float, ReraProject]]:
    """Registered layouts within the radius, nearest first. `skip`: registrations to leave out (see wrong_locations)."""
    dlat = radius_km / 110.574
    dlon = radius_km / (111.320 * max(0.1, math.cos(math.radians(lat))))
    rows = (
        db.query(ReraProject)
        .filter(ReraProject.lat.isnot(None), ReraProject.lon.isnot(None))
        .filter(ReraProject.lat.between(lat - dlat, lat + dlat), ReraProject.lon.between(lon - dlon, lon + dlon))
        .all()
    )
    out = []
    for p in rows:
        d = haversine_km(lat, lon, p.lat, p.lon)
        if d <= radius_km and p.reg_no not in skip:
            out.append((round(d, 2), p))
    out.sort(key=lambda x: x[0])
    return out[:limit]


# TNRERA often stores the whole registration wording in the name: "PARIMAL GARDEN Registration of Layout for House sites with 11 Plots comprised in S.No. ..."
_DESCRIPTION = re.compile(r"\s*[-–,(]?\s*\b(?:registrat\w*\s+(?:of|for)\b|layout\s+(?:of|for)\b|comprised\s+in\b|house\s+sites\b)", re.I)


def clean_name(name: str, limit: int = 150) -> str:
    """The layout's own name without the registration wording that follows it."""
    raw = " ".join((name or "").split())
    m = _DESCRIPTION.search(raw)
    cut = raw[: m.start()] if m else raw
    cut = cut.strip(" -–,(")
    return (cut or raw)[:limit].strip()


def display_name(p: ReraProject) -> str:
    """The layout's name; TNRERA has none for some, so those are named by their survey number and village."""
    name = clean_name(p.project_name)
    if name:
        return name
    first = p.survey_numbers[0] if p.survey_numbers else ""
    where = ", ".join(x for x in (f"T.S. No. {survey_token(first)}" if is_town(first) else f"S.No. {first}" if first else "", p.village) if x)
    return f"Layout at {where}"[:150] if where else f"Layout {p.reg_no}"


def suggest(rows: list[tuple[float, ReraProject]], *, from_year: int, min_plots: int, max_layouts: int, one_per_location: bool) -> set[str]:
    """Which nearby layouts get an EC search: the nearest ones registered since `from_year`, however new, except tiny ones.
    A layout whose plot count TNRERA does not state is kept. `rows` is nearest-first; returns the reg_no of at most `max_layouts` picks."""
    eligible = [(d, p) for d, p in rows
                if (p.reg_date is None or p.reg_date.year >= from_year) and (p.plots is None or p.plots >= min_plots)]
    if one_per_location:
        best: dict[tuple[float, float], ReraProject] = {}
        for _, p in eligible:
            k = (round(p.lat or 0, 3), round(p.lon or 0, 3))
            if k not in best or (p.plots or 0) > (best[k].plots or 0):
                best[k] = p
        eligible = [(d, p) for d, p in eligible if best[(round(p.lat or 0, 3), round(p.lon or 0, 3))] is p]
    seen: set[str] = set()  # one development registered twice under the same name: keep the nearest
    picks: list[ReraProject] = []
    for _, p in eligible:
        key = display_name(p).lower()
        if key not in seen:
            seen.add(key)
            picks.append(p)
    return {p.reg_no for p in picks[:max_layouts]}


def pick(db: Session, lat: float, lon: float, radius_km: float, s: dict[str, Any]) -> tuple[list[tuple[float, ReraProject]], set[str]]:
    """(every registered layout since the first year within the radius, nearest first; the reg_no of those that get an EC search).
    The one place that applies the rules in Settings, Nearby layouts."""
    from_year = int(s["nearby.from_year"])
    rows = nearby(db, lat, lon, radius_km, limit=1000, skip=wrong_locations(db) if s["nearby.skip_wrong_location"] else ())
    rows = [(d, p) for d, p in rows if p.reg_date is None or p.reg_date.year >= from_year]
    return rows, suggest(rows, from_year=from_year, min_plots=int(s["nearby.min_plots"]), max_layouts=int(s["nearby.max_layouts"]),
                         one_per_location=bool(s["nearby.one_per_location"]))


def unplaced(db: Session, rows: list[tuple[float, ReraProject]], from_year: int, within_km: float = 2.0) -> list[ReraProject]:
    """Registrations of the land's own villages for which TNRERA gives no map location, so their distance is unknown. The villages are
    those of the layouts within `within_km`."""
    here = {k for d, p in rows if d <= within_km and (k := _place_keys(p.village, p.taluk, p.district)["village"])}
    if not here:
        return []
    out = [p for p in db.query(ReraProject).filter(ReraProject.lat.is_(None), ReraProject.year >= from_year).all()
           if _place_keys(p.village, p.taluk, p.district)["village"] in here]
    return sorted(out, key=lambda p: p.reg_date or date.min, reverse=True)


def rank_by_proximity(hits: list[tuple[float, ReraProject]], lat: float, lon: float) -> list[tuple[float, ReraProject]]:
    """Several layouts can share a name; when the user gave coordinates, prefer the closest one. Scores are unchanged."""
    def key(h: tuple[float, ReraProject]) -> float:
        score, p = h
        if p.lat is None or p.lon is None:
            return score
        return score + 0.1 * max(0.0, 1 - haversine_km(lat, lon, p.lat, p.lon) / 5)
    return sorted(hits, key=key, reverse=True)


def rera_to_layout_fields(p: ReraProject) -> dict[str, Any]:
    return {
        "developer": developer(p.promoter),
        "project_name": display_name(p),
        "rera_no": p.reg_no,
        "launched_units": p.plots,
        "survey_numbers": list(p.survey_numbers or []),
        "village": p.village,
        "taluk": p.taluk,
        "district": p.district,
        "lat": p.lat,
        "lon": p.lon,
        "launch_date": p.reg_date,
        "completion_date": p.completion_date,
        "current_status": p.status if p.status and not re.search(r"\d", p.status) else "",
    }


def developer(promoter: str) -> str:
    # "M/s.MATRIX SHELTERS, Door No.12/6, ..." -> "MATRIX SHELTERS" ; "A PADMANABAN, Door No..." -> "A PADMANABAN"
    first = re.split(r",|\bDoor\b|\bNo\.?\s*\d", promoter or "", maxsplit=1)[0]
    first = re.sub(r"^\s*M/s\.?\s*", "", first, flags=re.I).strip(" .")
    return first.title() if first.isupper() else first
