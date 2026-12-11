"""Parse a TNREGINET Encumbrance Certificate (PDF printed from the portal) into structured entries."""
from __future__ import annotations

import io
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from .tamil import clean_names, fix_tamil

SQFT_PER = {
    "CENT": 435.6, "CENTS": 435.6,
    "SQUARE FEET": 1.0, "SQUARE FOOT": 1.0, "SQ FEET": 1.0, "SQ.FT": 1.0,
    "SQUARE METRE": 10.7639, "SQUARE METER": 10.7639, "SQUARE METRES": 10.7639, "SQUARE METERS": 10.7639,
    "ACRE": 43560.0, "ACRES": 43560.0,
    "HECTARE": 107639.1, "HECTARES": 107639.1,
    "GROUND": 2400.0, "GROUNDS": 2400.0,
    "ARE": 1076.391, "ARES": 1076.391,
}
_UNIT_ALT = "|".join(sorted((re.escape(u) for u in SQFT_PER), key=len, reverse=True))
_RE_QTY = re.compile(rf"(\d[\d,]*\.?\d*)\s*({_UNIT_ALT})\b", re.IGNORECASE)
_RE_DATE = re.compile(r"\d{2}-[A-Za-z]{3}-\d{4}")
_RE_DOC = re.compile(r"(\d+)\s*/\s*(\d{4})")


@dataclass
class ParsedEntry:
    serial: int = 0
    doc_no: str = ""
    doc_year: int | None = None
    nature: str = ""
    exec_date: date | None = None
    reg_date: date | None = None
    executants: list[str] = field(default_factory=list)
    claimants: list[str] = field(default_factory=list)
    consideration: float | None = None
    market_value: float | None = None
    pr_numbers: list[str] = field(default_factory=list)
    property_type: str = ""
    village: str = ""
    survey_extent: str = ""
    area_sqft: float | None = None
    plot_nos: list[str] = field(default_factory=list)
    layout_name: str = ""
    remarks: str = ""
    zone: str = ""
    district: str = ""
    sro: str = ""
    _dates: list[date] = field(default_factory=list, repr=False)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("_dates", None)
        return d


@dataclass
class ParsedEC:
    sro: str = ""
    village: str = ""
    survey_details: str = ""
    search_from: date | None = None
    search_to: date | None = None
    entries: list[ParsedEntry] = field(default_factory=list)


# ---------------------------------------------------------------- helpers
def parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(s, "%d-%b-%Y").date()
    except ValueError:
        return None


def parse_money(s: str | None) -> float | None:
    if not s:
        return None
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def extent_to_sqft(text: str) -> float | None:
    """Sum every '<qty> <unit>' in a Survey No-Extent string and convert to square feet."""
    total = 0.0
    found = False
    for qty, unit in _RE_QTY.findall(text or ""):
        try:
            total += float(qty.replace(",", "")) * SQFT_PER[unit.upper()]
            found = True
        except (ValueError, KeyError):
            continue
    return round(total, 2) if found else None


def _after_colon(cell: str) -> str:
    return cell.split(":", 1)[1].strip() if ":" in cell else cell.strip()


def _join(s: str) -> str:
    return " ".join(s.split())


# ---------------------------------------------------------------- core row parser
def parse_ec_rows(rows: Iterable[list[Any]]) -> ParsedEC:
    doc = ParsedEC()
    cur: ParsedEntry | None = None
    zone = district = sro = ""
    awaiting_values = False  # the price labels were at the foot of a page; their values open the next page

    def finish() -> None:
        nonlocal cur
        if cur is None:
            return
        if len(cur._dates) >= 1:
            cur.exec_date = cur._dates[0]
            cur.reg_date = cur._dates[-1]
        cur.area_sqft = extent_to_sqft(cur.survey_extent)
        doc.entries.append(cur)
        cur = None

    for raw in rows:
        cells = [(c or "").strip() for c in raw]
        if not any(cells):
            continue
        c0 = cells[0]
        joined = " ".join(cells)

        if c0.startswith("S.R.O /"):
            doc.sro = _after_colon(c0)
            continue
        if c0.startswith("Village /"):
            doc.village = _after_colon(c0)
            if len(cells) > 1:
                doc.survey_details = cells[1].rsplit(":", 1)[-1].strip()
            continue
        if c0.startswith("Zone:"):
            zone = _after_colon(c0)
            for c in cells:
                if c.startswith("District:"):
                    district = _after_colon(c)
                elif c.startswith("S.R.O:"):
                    sro = _after_colon(c)
            continue
        if c0.startswith("Sr.") or "Name of Executant" in joined and not c0.isdigit():
            continue

        if c0.isdigit() and len(cells) >= 6 and _RE_DOC.search(cells[1] or ""):
            awaiting_values = False
            finish()
            m = _RE_DOC.search(cells[1])
            cur = ParsedEntry(
                serial=int(c0),
                doc_no=f"{m.group(1)}/{m.group(2)}",
                doc_year=int(m.group(2)),
                nature=_join(cells[3]),
                executants=clean_names(raw[4] if len(raw) > 4 else ""),
                claimants=clean_names(raw[5] if len(raw) > 5 else ""),
                zone=zone, district=district, sro=sro,
            )
            cur._dates = [d for d in (parse_date(x) for x in _RE_DATE.findall(cells[2])) if d]
            continue

        if cur is None:
            continue

        # date continuation row: only dates present
        stripped = [c for c in cells if c]
        if all(_RE_DATE.fullmatch(c) for c in stripped):
            cur._dates += [d for d in (parse_date(c) for c in stripped) if d]
            continue

        if awaiting_values and len(cells) >= 4 and not any(c.startswith(("Consideration Value", "Market Value")) for c in cells):
            # 'Rs. 20,80,000/-' | 'Rs. 20,80,000/-' | '14056/2023, ...': the same three values, now without their labels
            if re.search(r"\d", cells[1]) or cells[1].strip() == "-":
                cur.consideration = parse_money(cells[1])
                cur.market_value = parse_money(cells[3])
                if len(cells) > 5:
                    cur.pr_numbers = [p.strip() for p in re.split(r"[,\n]", cells[5]) if p.strip() and p.strip() != "-"]
                awaiting_values = False
                continue

        for idx, cell in enumerate(cells):
            if not cell:
                continue
            if cell.startswith("Consideration Value"):
                cur.consideration = parse_money(_after_colon(cell))
                if not _after_colon(cell).strip():
                    awaiting_values = True
            elif cell.startswith("Market Value"):
                cur.market_value = parse_money(_after_colon(cell))
            elif cell.startswith("PR Number"):
                cur.pr_numbers = [p.strip() for p in re.split(r"[,\n]", _after_colon(cell)) if p.strip() and p.strip() != "-"]
            elif "Property Type" in cell:
                m = re.search(r"Property Type[^:\n]*:\s*([^\n]+)", cell)
                if m:
                    cur.property_type = _join(m.group(1))
            elif "Survey No-Extent" in cell:
                cur.survey_extent = _join(cell.split(":", 1)[1] if ":" in cell else cell)
            elif cell.startswith("Village & Street"):
                cur.village = _join(_after_colon(cell))
            elif "Plot No" in cell or "Layout Name" in cell:
                m = re.search(r"Plot No[^:\n]*:\s*([^\n]*?)(?=\s*(?:Layout Name|$))", cell, re.S)
                if m and m.group(1).strip():
                    cur.plot_nos = [p.strip() for p in re.split(r"[,&]|\band\b", m.group(1)) if p.strip()]
                m = re.search(r"Layout Name[^:\n]*:\s*(.+)", cell, re.S)
                if m:
                    cur.layout_name = _join(m.group(1))
            elif cell.startswith("Schedule Remarks"):
                cur.remarks = _join(fix_tamil(_after_colon(cell)))[:600]

    finish()
    return doc


# ---------------------------------------------------------------- PDF front door
def parse_ec_pdf(source: str | Path | bytes) -> ParsedEC:
    import pdfplumber

    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else str(source)
    rows: list[list[Any]] = []
    first_text = ""
    with pdfplumber.open(stream) as pdf:
        for i, page in enumerate(pdf.pages):
            if i == 0:
                first_text = page.extract_text() or ""
            for table in page.extract_tables():
                rows.extend(table)
    doc = parse_ec_rows(rows)
    m = re.search(r"Search Period[^:]*:\s*(\d{2}-[A-Za-z]{3}-\d{4})\s*-\s*(\d{2}-[A-Za-z]{3}-\d{4})", first_text)
    if m:
        doc.search_from, doc.search_to = parse_date(m.group(1)), parse_date(m.group(2))
    return doc
