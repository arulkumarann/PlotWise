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
from .lead_class import ACRE, LABEL, label
from .lead_doubles import who

FILL = {"good": "A8E6A1", "mid": "FFE699", "avg": "F8CBAD", "bad": "F4A6A6", "": "E3E3E3"}  # green, yellow, orange, red, grey (not classified)
CLASSES = ("good", "mid", "avg", "bad", "")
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
    ("PROFIT %", "profit_pct", 11),
    ("PLOTS FROM THIS LAND", "plots", 12),
    ("PLOTS SOLD PER MONTH BY A NEARBY LAYOUT (AVERAGE)", "sold_month", 19),
    ("MONTHS TO SELL ALL PLOTS", "sell_months", 13),
    ("PROFIT % PER MONTH", "profit_month", 12),
    ("TOTAL COST (INR PER SQFT OF PLOT)", "total_cost", 17),
    ("NEARBY PLOT PRICE (INR PER SQFT)", "market", 16),
    ("PRICE FROM", "price_from", 20),
    ("LAND PRICE ASKED (INR PER SQFT)", "asking", 16),
    ("LAND PRICE ASKED (CR PER ACRE)", "ask_cr", 14),
    ("HIGHEST LAND PRICE FOR 'BEST' (CR PER ACRE)", "max_cr", 18),
    ("EC ANALYSIS", "ec_text", 22),
    ("REPEAT OFFER", "repeat", 14),
    ("SAME LAND ALSO FROM", "also_from", 22),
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
    return ""


def values(L: Lead, repeat_min: int = 2, others: list[Any] | None = None) -> dict[str, Any]:
    bench = (L.class_metrics or {}).get("bench") or {}
    p = (L.class_metrics or {}).get("profit") or {}
    best = next((x["max_per_acre"] for x in p.get("levels") or [] if x["cls"] == "good"), None)
    asking = _asking(L)
    speed = (L.class_metrics or {}).get("pace") or {}
    v = {a: getattr(L, a, "") or "" for _, a, _ in TEMPLATE}
    v["pin_url"] = pin_link(L)
    v["party_type"] = (L.party_type or "").upper()
    v["mode"] = (L.mode or "").upper()
    v.update(class_label=label(L), class_reason=L.class_reason or "", asking=asking or "",
             profit_pct=p.get("pct", ""), total_cost=p.get("total_cost", ""), ask_cr=round(asking * ACRE / 1e7, 2) if asking and L.deal_type != "JV" else "",
             max_cr=round(best / 1e7, 2) if best else "",
             plots=speed.get("plots") or "", sold_month=round(speed["each"], 1) if speed.get("each") else "", sell_months=speed.get("months") or "", profit_month=speed.get("per_month") or "",
             market=bench.get("market_ppsf") or "", price_from=_price_from(bench), ec_text=EC_TEXT.get(L.ec_status, ""),
             repeat=f"Yes, {L.offer_count} times" if (L.offer_count or 1) >= repeat_min else "", also_from=", ".join(who(o) for o in others or []))
    return v


def sheet(leads: list[Lead], repeat_min: int = 2, doubles: dict[str, list[Any]] | None = None) -> dict[str, Any]:
    """`doubles`: lead id -> the leads of other people about the same land (lead_doubles)."""
    cols = [{"label": h, "key": a, "width": w} for h, a, w in TEMPLATE + EXTRA]
    rows = []
    for L in leads:
        v = values(L, repeat_min, (doubles or {}).get(L.id))
        rows.append({"id": L.id, "cls": L.lead_class, "fill": FILL.get(L.lead_class, FILL[""]), "cells": [v[c["key"]] for c in cols],
                     "analysis_id": L.analysis_id})
    return {"columns": cols, "rows": rows, "legend": [{"cls": k, "label": LABEL[k], "fill": FILL[k]} for k in CLASSES]}


def build(leads: list[Lead], repeat_min: int = 2, doubles: dict[str, list[Any]] | None = None) -> bytes:
    data = sheet(leads, repeat_min, doubles)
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
            if data["columns"][i - 1]["key"] in ("asking", "market", "total_cost") and v != "":
                cell.number_format = "#,##0"
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(data['columns']))}{max(1, len(data['rows']) + 1)}"
    key = wb.create_sheet("Colour key")
    for r, item in enumerate([(LABEL[k], k) for k in CLASSES], 1):
        c = key.cell(row=r, column=1, value=item[0])
        c.fill, c.font = PatternFill("solid", fgColor=FILL[item[1]]), font
    key.column_dimensions["A"].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def preview_workbook(data: bytes, max_rows: int = 5000, max_cols: int = 200) -> dict[str, Any]:
    """Any generated workbook as plain rows for the website: exactly what the Excel shows, with its colours, links, column widths,
    merged cells and frozen part. A cell is {v} plus bg / b / h (fill colour, bold, link) only where it has them."""
    from datetime import date, datetime

    from openpyxl import load_workbook
    from openpyxl.utils.cell import coordinate_to_tuple

    wb = load_workbook(io.BytesIO(data), data_only=True)
    out = []
    for ws in wb.worksheets:
        n_cols = min(ws.max_column, max_cols)
        rows = []
        for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row, max_rows), max_col=n_cols):
            cells = []
            for c in r:
                v = c.value
                if isinstance(v, (datetime, date)):
                    v = v.strftime("%d-%b-%Y") if "d" in (c.number_format or "").lower() else v.strftime("%b-%y")
                elif isinstance(v, float):
                    v = round(v, 6 if abs(v) < 200 and not (c.number_format or "").startswith("0.0") else 2)
                cell: dict[str, Any] = {"v": "" if v is None else v}
                if c.fill and c.fill.fill_type == "solid" and isinstance(c.fill.fgColor.rgb, str):
                    cell["bg"] = c.fill.fgColor.rgb[-6:]
                if c.font and c.font.bold:
                    cell["b"] = True
                if c.hyperlink and str(c.hyperlink.target or "").startswith(("https://", "http://")):
                    cell["h"] = c.hyperlink.target
                cells.append(cell)
            rows.append(cells)
        merges = [{"r": m.min_row - 1, "c": m.min_col - 1, "rs": m.max_row - m.min_row + 1, "cs": min(m.max_col, n_cols) - m.min_col + 1} for m in ws.merged_cells.ranges
                  if m.min_row <= max_rows and m.min_col <= n_cols]
        top, left = coordinate_to_tuple(ws.freeze_panes) if ws.freeze_panes else (1, 1)
        out.append({"name": ws.title, "rows": rows, "merges": merges, "truncated": ws.max_row > max_rows or ws.max_column > max_cols,
                    "total_rows": ws.max_row, "total_cols": ws.max_column, "head": top - 1, "left": left - 1,
                    "widths": [round(ws.column_dimensions[get_column_letter(i)].width or 13) if get_column_letter(i) in ws.column_dimensions else 13 for i in range(1, n_cols + 1)]})
    return {"sheets": out}
