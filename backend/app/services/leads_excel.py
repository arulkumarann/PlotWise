"""Excel 1: the lead sheet, in the client's template (13 columns), one row per lead, the whole row coloured by class.

A few extra columns follow the template (class, why, prices, EC status, repeat) so the sheet explains its own colours.
The website shows exactly these rows (`sheet()`), and the download is built from the same function, so what you see is what you get.
"""
from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..models import Lead
from .lead_class import LABEL

FILL = {"good": "A8E6A1", "mid": "FFE699", "bad": "F4A6A6", "": "E3E3E3"}  # green, yellow, red, grey (not classified)
HEADER_FILL = "4472C4"

# header exactly as in the client's sample, attribute, width
TEMPLATE: list[tuple[str, str, int]] = [
    ("MEDIATOR NAME", "mediator_name", 20),
    ("MOBILE NUMBER", "mobile", 14),
    ("MEDIATOR / OWNER", "party_type", 14),
    ("MODE / SOURCE", "mode", 13),
    ("OR/JV", "deal_type", 8),
    ("LAND EXTENT", "land_extent", 15),
    ("LAND DETAILS [INCLUDING LAND MARK, NAME OF THE ROAD]", "land_details", 52),
    ("ROAD WIDTH", "road_width", 13),
    ("FRONTAGE", "frontage", 13),
    ("IF OUTRIGHT WHATS THE PRICE ? AND IF J.V RATIO/ADVANCE ?", "price_terms", 32),
    ("PIN LOCATION", "pin_url", 34),
    ("VC REMARKS", "vc_remarks", 22),
    ("MEETING SCHEDULE", "meeting_schedule", 28),
]
EXTRA: list[tuple[str, str, int]] = [
    ("LEAD CLASS", "class_label", 14),
    ("WHY", "class_reason", 54),
    ("ASKING / IMPLIED (INR PER SQFT)", "asking", 16),
    ("NEARBY PLOT PRICE (INR PER SQFT)", "market", 16),
    ("PRICE FROM", "price_from", 20),
    ("EC ANALYSIS", "ec_text", 22),
    ("REPEAT OFFER", "repeat", 14),
]
EC_TEXT = {"none": "", "no_pin": "Waiting for a pin", "queued": "Ready to run", "preparing": "Preparing", "running": "Running",
           "review": "Done", "failed": "Needs attention"}


def pin_link(L: Lead) -> str:
    if L.pin_url:
        return L.pin_url
    return f"https://www.google.com/maps?q={L.lat:.6f},{L.lon:.6f}" if L.lat is not None and L.lon is not None else ""


def _asking(L: Lead) -> int | None:
    m = (L.class_metrics or {}).get("bench") or {}
    mp = m.get("market_ppsf")
    if L.deal_type == "JV":
        r = (L.class_metrics or {}).get("ratio_pct")
        return round(mp * r / 100) if mp and r is not None else None
    return round(L.ask_per_sqft) if L.ask_per_sqft else None


def _price_from(bench: dict[str, Any]) -> str:
    if not bench.get("market_ppsf"):
        return ""
    if bench.get("price_source") == "web":
        return f"Websites ({(bench.get('web') or {}).get('n', 0)} adverts)"
    return "Registered (EC)"


def values(L: Lead, repeat_min: int = 2) -> dict[str, Any]:
    bench = (L.class_metrics or {}).get("bench") or {}
    v = {a: getattr(L, a, "") or "" for _, a, _ in TEMPLATE}
    v["pin_url"] = pin_link(L)
    v["party_type"] = (L.party_type or "").upper()
    v["mode"] = (L.mode or "").upper()
    v.update(class_label=LABEL.get(L.lead_class, ""), class_reason=L.class_reason or "", asking=_asking(L) or "",
             market=bench.get("market_ppsf") or "", price_from=_price_from(bench), ec_text=EC_TEXT.get(L.ec_status, ""),
             repeat=f"Yes, {L.offer_count} times" if (L.offer_count or 1) >= repeat_min else "")
    return v


def sheet(leads: list[Lead], repeat_min: int = 2) -> dict[str, Any]:
    cols = [{"label": h, "key": a, "width": w} for h, a, w in TEMPLATE + EXTRA]
    rows = []
    for L in leads:
        v = values(L, repeat_min)
        rows.append({"id": L.id, "cls": L.lead_class, "fill": FILL.get(L.lead_class, FILL[""]), "cells": [v[c["key"]] for c in cols],
                     "analysis_id": L.analysis_id})
    return {"columns": cols, "rows": rows, "legend": [{"cls": k, "label": LABEL[k], "fill": FILL[k]} for k in ("good", "mid", "bad", "")]}


def build(leads: list[Lead], repeat_min: int = 2) -> bytes:
    data = sheet(leads, repeat_min)
    wb = Workbook()
    ws = wb.active
    ws.title = "Leads"
    font = Font(name="Cambria", size=10)
    thin = Side(style="thin", color="808080")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for i, c in enumerate(data["columns"], 1):
        cell = ws.cell(row=1, column=i, value=c["label"])
        cell.font = Font(name="Cambria", size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
        ws.column_dimensions[get_column_letter(i)].width = c["width"]
    ws.row_dimensions[1].height = 42
    pin_col = next(i for i, c in enumerate(data["columns"], 1) if c["key"] == "pin_url")
    for r, row in enumerate(data["rows"], 2):
        fill = PatternFill("solid", fgColor=row["fill"])
        for i, v in enumerate(row["cells"], 1):
            cell = ws.cell(row=r, column=i, value=v if v != "" else None)
            if isinstance(v, str) and v.startswith("="):
                cell.data_type = "s"  # chat text such as "=> 2 acres" is text, never a formula
            cell.font, cell.fill, cell.border = font, fill, border
            cell.alignment = Alignment(horizontal="left" if data["columns"][i - 1]["key"] in ("land_details", "class_reason", "pin_url") else "center",
                                       vertical="center", wrap_text=True)
            if i == pin_col and v:
                cell.hyperlink = str(v)
                cell.font = Font(name="Cambria", size=10, color="0563C1", underline="single")
            if data["columns"][i - 1]["key"] in ("asking", "market") and v != "":
                cell.number_format = "#,##0"
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(data['columns']))}{max(1, len(data['rows']) + 1)}"
    key = wb.create_sheet("Colour key")
    for r, item in enumerate([("Good", "good"), ("Mid", "mid"), ("Bad", "bad"), ("Not classified", "")], 1):
        c = key.cell(row=r, column=1, value=item[0])
        c.fill, c.font = PatternFill("solid", fgColor=FILL[item[1]]), font
    key.column_dimensions["A"].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def preview_workbook(data: bytes, max_rows: int = 400, max_cols: int = 120) -> dict[str, Any]:
    """Any generated workbook as plain rows for the website: values, the header fill, and merged cells (Excel 2 and others)."""
    from datetime import date, datetime

    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb.worksheets:
        rows = []
        for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row, max_rows), max_col=min(ws.max_column, max_cols)):
            cells = []
            for c in r:
                v = c.value
                if isinstance(v, (datetime, date)):
                    v = v.strftime("%b-%y") if "mmm" in (c.number_format or "") else v.strftime("%d-%b-%Y")
                elif isinstance(v, float):
                    v = round(v, 2)
                fg = c.fill.fgColor.rgb if c.fill and c.fill.fill_type == "solid" and isinstance(c.fill.fgColor.rgb, str) else None
                cells.append({"v": "" if v is None else v, "bg": fg[-6:] if fg else None, "b": bool(c.font and c.font.bold)})
            rows.append(cells)
        merges = [{"r": m.min_row - 1, "c": m.min_col - 1, "rs": m.max_row - m.min_row + 1, "cs": m.max_col - m.min_col + 1} for m in ws.merged_cells.ranges
                  if m.min_row <= max_rows]
        out.append({"name": ws.title, "rows": rows, "merges": merges, "truncated": ws.max_row > max_rows or ws.max_column > max_cols,
                    "total_rows": ws.max_row, "total_cols": ws.max_column})
    return {"sheets": out}
