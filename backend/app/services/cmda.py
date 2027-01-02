"""Layouts approved by CMDA, the planning authority for Chennai and the land around it. Its website lists every layout it approved with the plan
itself as a PDF; the plan says the survey numbers, the village, how many plots and how much land. Many of them are not on TNRERA's list.

Two public lists, no login and no CAPTCHA:
  ApprovedLayout/<year>.htm                 approved on paper, until 2024: number, local body, village, plan
  OnlinePPAApprovalDetails/<year>.html      approved online, since 2022, mixed with buildings: file number, date, plan (the village is on the plan)
"""
from __future__ import annotations

import html
import io
import logging
import re
from datetime import date
from typing import Any, Callable
from urllib.parse import quote, urljoin

import httpx

from . import tnrera

BASE = "https://www.cmdachennai.gov.in/"
PAPER = BASE + "ApprovedLayout/{year}.htm"
ONLINE = BASE + "OnlinePPAApprovalDetails/{year}.html"
LIST_URL = BASE + "ApprovedLayout.html"
LAST_PAPER_YEAR = 2024
SQFT_PER_SQM = 10.7639
MAX_PDF = 20_000_000
UA = {"User-Agent": "Mozilla/5.0 (compatible; layout-list-reader)"}


class CmdaError(RuntimeError):
    pass


# ---------------------------------------------------------------- the lists
def _table(page: str) -> list[tuple[list[str], list[str]]]:
    """Every row of the page: (the text of its cells, its links)."""
    out = []
    for tr in re.findall(r"<tr.*?</tr>", page, re.S | re.I):
        cells = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        out.append((cells, [html.unescape(h) for h in re.findall(r'href="([^"]+)"', tr, re.I)]))
    return out


def _row(no: str, year: int, url: str, body: str = "", village: str = "", on: date | None = None) -> dict[str, Any]:
    return {"key": f"cmda:{no}"[:120], "no": no, "year": year, "approved": on, "body": body, "village": village,
            "url": urljoin(BASE, quote(url.strip(), safe="/:%?=&"))}


def paper_list(page: str, year: int) -> list[dict[str, Any]]:
    """SNo | Approval No. ('20/2024') | Local body | Village | plan"""
    out = []
    for cells, links in _table(page):
        pdf = next((h for h in links if h.lower().endswith(".pdf")), "")
        if pdf and len(cells) >= 4 and re.search(r"\d", cells[1]):
            out.append(_row(re.sub(r"\s+", "", cells[1]), year, pdf, _spaced(cells[2]), cells[3].strip(" .")))
    return out


def online_list(page: str, year: int) -> list[dict[str, Any]]:
    """Sl. No. | File No. | Permit No. | Permit Issued Date | (Village) | Building Category ('Layout') | four PDFs"""
    out = []
    for cells, links in _table(page):
        pdf = next((h for h in links if re.search(r"ApprovedPlan\.pdf$", h, re.I)), "")
        if not pdf or len(cells) < 5 or not re.search(r"/\s*(?:LAYOUT|SUB)", cells[1], re.I) and not any(re.match(r"layout|sub.?division", c, re.I) for c in cells[2:7]):
            continue
        m = re.search(r"\b(\d\d)-(\d\d)-(\d{4})\b", " ".join(cells[2:5]))
        on = date(int(m[3]), int(m[2]), int(m[1])) if m else None
        out.append(_row(re.sub(r"\s+", "", cells[1]), on.year if on else year, pdf, on=on))
    return out


def _spaced(body: str) -> str:
    """'KattankolathurPU' -> 'Kattankolathur PU'"""
    return " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", body).split())


# ---------------------------------------------------------------- the plan
_TITLE = re.compile(
    r"IN\s*(?:PART\s*OF\s*)?\(?((?:OLD\s*|NEW\s*|PRESENT\s*)?(?:[RT]\.?\s*)?S(?:URVEY|\.)?\s*(?:F\.?\s*)?NO\.?S?[\s.:\-]*(?:T\.?\s*S\.?\s*NOS?[\s.:]*)?\d.{0,1500}?)"
    r"(?<![A-Z])OF\s*(?=[A-Z'\"\u2018\u201c(])([^\d:;,\[\]]{2,60}?)\s*(?:VILLAGE|TOWN)", re.I)
_LIST_WORDS = re.compile(r"AND|PART|PT|OLD|NEW|PER|PATTA|TSLR|FMB|DOC(?:UMENT)?|NOS?|SURVEY|BLOCK|WARD|COMPRISED|TOWN|CORRESPONDING|PRESENT(?:LY)?|FORMERLY", re.I)
# the number follows at once or after a remark in brackets: 'NO.OF.PLOTS : 24 Nos', 'NO.OF.PLOTS (RESIDENTIAL) (93 TO 100) : 8'
_NUMBER = r"\s*(?:\([^)]{0,40}\)\s*){0,2}[:=\-]*\s*(\d{1,4})(?!\d|\s*SQ|\.\d)"
_PLOTS = (r"TOTAL\s*NO\.?\s*OF\.?\s*PLOTS?" + _NUMBER, r"NO\.?\s*OF\.?\s*(?:RESIDENTIAL\s*|REGULAR\s*)?PLOTS?" + _NUMBER,
          r"(?<!\d)(\d{1,4})\s*NOS?\.?\s*NO\.?\s*OF\.?\s*PLOTS?\s*[:=\-]")
_EXTENT = re.compile(r"(?:SITE|TOTAL|LAYOUT)\s*(?:SITE\s*)?(?:EXTENT|AREA)\s*(?:\([^)]{0,60}\))?\s*[:=\-]?\s*(\d[\d,]*(?:\.\d+)?)\s*SQ", re.I)
_INSIDE = re.compile(r"(?:LYING|LIES|SITUATED|COMPRISED)\s*IN\s*(?:THE\s*)?(?:ALREADY\s*)?APPROVED\s*LAYOUT|SUB\s*-?\s*DIVISION\s*OF\s*(?:THE\s*)?(?:PLOT|PUBLIC|COMMERCIAL|SHOP|SCHOOL)|LAYOUT\s*OF\s*(?:THE\s*)?PUBLIC\s*PURPOSE", re.I)


def _plain(numbers: str) -> str:
    """'3AND222/2pt (OLD S.No.9/1)' -> '3 and 222/2pt': the old numbers in brackets go, except in a city, where both are needed."""
    if not re.search(r"T\.?\s*S\.?\s*NO", numbers, re.I):
        numbers = re.sub(r"\((?:[^()]*\b)?(?:OLD|AS\s*PER|FORMERLY)[^()]*\)?", " ", numbers, flags=re.I)
    return re.sub(r"AND(?=\s*[\dSTN(])", " and ", numbers, flags=re.I)


def read_plan(text: str) -> dict[str, Any]:
    """The facts written on a plan: {"surveys", "village", "plots", "extent_sqft", "inside"}; only those that stand there. `inside`: the
    plan divides a few plots of a layout that was approved before, so it is not a new layout."""
    t = " ".join((text or "").split())
    out: dict[str, Any] = {}
    best = None
    for m in _TITLE.finditer(t):
        # a drawing gives its words in any order: when the sentence is mixed with other words or measurements it is not trusted
        odd = re.findall(r"[A-Za-z]{3,}", _LIST_WORDS.sub(" ", m[1]))
        if len(odd) > 1 or re.search(r"\d+\.\d+[^/]{0,3}\d+\.\d+", m[1]):
            continue
        before = t[max(0, m.start() - 260):m.start()].upper()
        score = ("HOUSE" in before[-60:] or "LAYOUT" in before[-60:], len(m[1]))
        if best is None or score > best[0]:
            best = (score, m, before)
    if best:
        m = best[1]
        surveys = tnrera._parse_place(f"comprised in {_plain(m[1])} of X Village")[0]
        out["surveys"] = [s for s in surveys if re.match(r"(?:T\.S\. )?\d{1,4}(?:[/A-Z]|$)", s)]
        name = re.split(r"(?<![A-Z])OF\s+", m[2].upper())[-1]
        inner = re.search(r"\(([^)]{3,40})\)?", name)
        name = re.sub(r"\([^)]*\)?", " ", name)
        name = re.sub(r"[^A-Z\-. ]+", " ", name if len(re.sub(r"[^A-Z]", "", name)) > 2 or not inner else inner[1])
        name = re.sub(r"\s*-\s*([A-Z])$", r" \1", " ".join(name.split()).strip(" .-"))
        out["village"] = name.title()
        out["inside"] = bool(_INSIDE.search(best[2]))
    for rx in _PLOTS:
        n = [int(x) for x in re.findall(rx, t, re.I)]
        if n and max(n) > 0:
            out["plots"] = max(n)
            break
    if m := _EXTENT.search(t):
        sqm = float(m[1].replace(",", ""))
        if 200 <= sqm <= 5_000_000:
            out["extent_sqft"] = round(sqm * SQFT_PER_SQM)
    return {k: v for k, v in out.items() if v}


def pdf_text(body: bytes) -> str:
    from pypdf import PdfReader
    log = logging.getLogger("pypdf")
    log.setLevel(logging.ERROR)  # it reports every small fault of a drawing program
    r = PdfReader(io.BytesIO(body))
    return " ".join((p.extract_text() or "") for p in r.pages[:2])


# ---------------------------------------------------------------- reading the website
def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0), headers=UA, follow_redirects=True, transport=transport)


def fetch_list(years: list[int], c: httpx.Client, say: Callable[[str], None] = lambda _m: None) -> list[dict[str, Any]]:
    """Every layout on both lists for these years. A year that has no page yet is skipped; when no page at all could be read it is an error."""
    out: dict[str, dict[str, Any]] = {}
    read, last = 0, ""
    for year in years:
        for url, parse in ((PAPER, paper_list), (ONLINE, online_list)):
            if url is PAPER and year > LAST_PAPER_YEAR + 1 or url is ONLINE and year < 2022:
                continue
            try:
                r = c.get(url.format(year=year))
                if r.status_code == 404:
                    continue
                r.raise_for_status()
            except httpx.HTTPError as e:
                last = type(e).__name__
                continue
            rows = parse(r.text, year)
            read += bool(rows)
            out.update({x["key"]: x for x in rows})
            say(f"{year}: {len(rows)} layouts on the list" if rows else f"{year}: nothing on the list")
    if not read:
        raise CmdaError(f"CMDA's website did not give its list ({last or 'empty pages'})")
    return list(out.values())


_LETTER = re.compile(r"((?:[RT]\.?\s*)?S(?:URVEY|\.)?\s*(?:F\.?\s*)?NO\.?S?[\s.:\-]*\d.{0,1500}?\bVILLAGE\b.{0,160}?\bDISTRICT\b)", re.I)


def read_letter(text: str) -> dict[str, Any]:
    """The land of an online approval: {"surveys", "village", "taluk", "district"}. Nothing else of the letter is kept: it names the applicant."""
    m = _LETTER.search(" ".join((text or "").split()))
    if not m:
        return {}
    surveys, village, taluk, district = tnrera._parse_place("comprised in " + re.sub(r"\s+-\s+(?=['\"]?[A-Z]['\"]?\s+Village)", "-", _plain(m[1]), flags=re.I))
    if re.search(r"\d|layout|approved|\bno\b", village, re.I) or len(village.split()) > 4:  # '... in approved layout No. 12 of Kovur Village'
        named = re.findall(r"\bof\s+([A-Za-z][A-Za-z.'\- ]{2,40}?)\s+Village", m[1], re.I)
        village = re.split(r"\bof\s+", named[-1], flags=re.I)[-1] if named else ""
    village = re.sub(r"[-\s]+['\"]?([A-Z])['\"]?$", r" \1", re.sub(r"^(?:.*\s)?of\s+", "", village, flags=re.I))  # 'Ward C of Kovur'
    surveys = [n for n in surveys if re.match(r"(?:T\.S\.\s*)?\d", n)]  # not 'Plot No. 26B'
    return {k: v for k, v in (("surveys", surveys), ("village", village), ("taluk", taluk), ("district", district)) if v}


def _pdf(url: str, c: httpx.Client) -> str:
    """The text of a PDF on the website; "" when there is none at this address (the website answers with a page instead)."""
    r = c.get(url)
    if r.status_code == 404:
        return ""
    r.raise_for_status()
    return pdf_text(r.content) if r.content[:4] == b"%PDF" and len(r.content) <= MAX_PDF else ""


def fetch_facts(url: str, c: httpx.Client) -> dict[str, Any]:
    """What is written about one layout: on its plan and, for an online approval, on its letter, which says the place in one sentence."""
    out = read_plan(_pdf(url, c))
    if url.endswith("ApprovedPlan.pdf"):
        out |= read_letter(_pdf(url.removesuffix("ApprovedPlan.pdf") + "ApprovalLetter.pdf", c))
    return out
