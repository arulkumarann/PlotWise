"""Build the Excel deliverable in the client's sample format (details B-R, absorption, price trend).

`build_workbook` is one analysis. `build_final` is Excel 2 for every analysed lead together: the same columns, one band per lead.
Two sheets count by month: "Sold by month" (every nearby layout) and "This land by month" (how fast its own plots would sell, and the profit so far).
Column A holds the letter (A, B, C...) each layout has on the website's map, and the project name opens its location.
"""
from __future__ import annotations

import io
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import pace
from .analytics import from_qindex, month_from, month_index, month_key, parse_qlabel, qindex, qkey, qlabel, quarter_of

HEADER_FILL = PatternFill("solid", fgColor="222B35")
SUB_FILL = PatternFill("solid", fgColor="2F5597")
ALT_FILL = PatternFill("solid", fgColor="F3F6FB")
THIN = Side(style="thin", color="9AA5B8")
MED = Side(style="medium", color="222B35")

DETAIL_COLS: list[tuple[str, str, str, str, int]] = [
    # header, attribute, number format, alignment, width
    ("Developer Name", "developer", "General", "left", 37),
    ("Project Name", "project_name", "General", "left", 35),
    ("Phase", "phase", "General", "center", 8),
    ("City", "city", "General", "left", 13),
    ("Region", "region", "General", "left", 20),
    ("Micro market", "micro_market", "General", "left", 22),
    ("Project Type", "project_type", "General", "center", 13),
    ("Current Status", "current_status", "General", "center", 12),
    ("Launched Sqft", "launched_sqft", "#,##0", "center", 12),
    ("Launched Units", "launched_units", "#,##0", "center", 11),
    ("Unsold Units", "unsold_units", "#,##0", "center", 9),
    ("UnitSize in Sqft (Range)", "unit_size_range", "General", "center", 12),
    ("Launch BSP (INR/Sqft)", "launch_bsp", "#,##0", "center", 12),
    ("Current BSP\nINR/Sqft\n(Range)", "current_bsp", "General", "center", 17),
    ("%\n Absorbed", "absorbed_pct", "0.00", "center", 11),
    ("Launch Date", "launch_date", "mmm-yy", "center", 10),
    ("Completion Date", "completion_date", "mmm-yy", "center", 12),
]


def quarter_columns(settings: dict[str, Any], last_sale_iso: str | None, today: date | None = None) -> tuple[list[tuple[int, int]], tuple[int, int], tuple[int, int]]:
    basis = str(settings.get("excel.quarter_basis", "calendar"))
    today = today or date.today()
    start = parse_qlabel(str(settings.get("excel.start_quarter", "Q3-2007")))
    end = quarter_of(today, basis)
    if last_sale_iso:
        y, m, d = (int(x) for x in last_sale_iso.split("-"))
        lq = quarter_of(date(y, m, d), basis)
        if qindex(*lq) > qindex(*end):
            end = lq
    cols = [from_qindex(i) for i in range(qindex(*start), qindex(*end) + 1)]
    return cols, start, end


def _cell(ws, row: int, col: int, value: Any, font: Font, fmt: str = "General", align: str = "center", wrap: bool = False, fill=None, border=None):
    c = ws.cell(row=row, column=col, value=value)
    c.font = font
    c.number_format = fmt
    c.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
    if fill:
        c.fill = fill
    if border:
        c.border = border
    return c


def mark(i: int) -> str:
    """0 -> A, 1 -> B ... 25 -> Z, 26 -> AA: the letter a layout has on the map."""
    return get_column_letter(i + 1)


def maps_url(lat: float | None, lon: float | None) -> str:
    return f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}" if lat is not None and lon is not None else ""


def marks(layouts: list[Any]) -> dict[str, str]:
    """Layout id -> letter, in the order the website lists them (included layouts, without the subject land)."""
    return {l.id: mark(i) for i, l in enumerate([l for l in layouts if l.enabled and l.role != "subject"])}


def _listed(layouts: list[Any], settings: dict[str, Any]) -> list[Any]:
    return [l for l in layouts if l.enabled and (l.role != "subject" or settings.get("excel.include_subject"))]


def build_workbook(
    analysis: Any,
    layouts: list[Any],
    entries_by_layout: dict[str, list[Any]],
    settings: dict[str, Any],
    today: date | None = None,
    land: dict[str, Any] | None = None,
    own: dict[str, str] | None = None,
) -> bytes:
    """`land` = the lead's own pace (lead_class metrics), when the analysis belongs to a lead. `own` = the EC entries that are about the
    layout itself (analytics.belongs): they are listed before the others of the same survey numbers."""
    lat = f"{analysis.subject_lat:.6f}" if analysis.subject_lat is not None else "-"
    lon = f"{analysis.subject_lon:.6f}" if analysis.subject_lon is not None else "-"
    title = str(settings.get("excel.title", "")).format(radius=_num(analysis.radius_km), lat=lat, lon=lon)
    group = {"label": "", "lat": analysis.subject_lat, "lon": analysis.subject_lon, "fill": None, "layouts": layouts, "pace": land}
    return _build([group], entries_by_layout, settings, title, today, combined=False, own=own)


def build_final(groups: list[dict[str, Any]], entries_by_layout: dict[str, list[Any]], settings: dict[str, Any], today: date | None = None) -> bytes:
    """Excel 2 for all analysed leads. Each group: {label, short, lat, lon, fill, layouts, pace} (`short` names the lead in the other sheets). `entries_by_layout` holds the counted sales only:
    the full ECs run to thousands of rows per lead and stay in each lead's own Excel."""
    return _build(groups, entries_by_layout, settings, "Plotted Development Projects around each analysed lead", today, combined=True)


def _build(groups: list[dict[str, Any]], entries_by_layout: dict[str, list[Any]], settings: dict[str, Any], title: str, today: date | None, combined: bool,
           own: dict[str, str] | None = None) -> bytes:
    today = today or date.today()
    fname = str(settings.get("excel.font", "Century Gothic"))
    empty = str(settings.get("excel.empty_marker", "-"))
    basis = str(settings.get("excel.quarter_basis", "calendar"))
    f_body = Font(name=fname, size=9)
    f_link = Font(name=fname, size=9, color="0563C1", underline="single")
    f_head = Font(name=fname, size=9, bold=True, color="FFFFFF")
    f_title = Font(name=fname, size=9, bold=True)

    shown = [(g, _listed(g["layouts"], settings), marks(g["layouts"])) for g in groups]
    last_sale = max((l.metrics.get("last_sale") for _, rows, _ in shown for l in rows if l.metrics and l.metrics.get("last_sale")), default=None)
    qcols, start_q, end_q = quarter_columns(settings, last_sale, today)
    ongoing = quarter_of(today, basis)

    wb = Workbook()
    ws = wb.active
    ws.title = str(settings.get("excel.sheet_name", "PlotWise data - Plotted"))[:31]
    ws.sheet_view.showGridLines = False

    n_detail = len(DETAIL_COLS)
    c_detail0 = 2  # column B
    c_abs0 = c_detail0 + n_detail  # cum column
    c_abs_q0 = c_abs0 + 1
    c_price0 = c_abs_q0 + len(qcols)
    last_col = c_price0 + len(qcols) - 1

    # ---- row 1: group titles
    _cell(ws, 1, c_detail0, title, f_title, align="left")
    ws.merge_cells(start_row=1, start_column=c_detail0, end_row=1, end_column=c_abs0 - 1)
    _cell(ws, 1, c_abs0, "Absorption (in Units)", f_title)
    ws.merge_cells(start_row=1, start_column=c_abs0, end_row=1, end_column=c_price0 - 1)
    _cell(ws, 1, c_price0, "Price Trend (INR/sqft)", f_title)
    ws.merge_cells(start_row=1, start_column=c_price0, end_row=1, end_column=last_col)

    # ---- row 2: headers
    hb = Border(left=MED, right=MED, top=MED, bottom=MED)
    for i, (h, _, _, _, w) in enumerate(DETAIL_COLS):
        _cell(ws, 2, c_detail0 + i, h, f_head, wrap=True, fill=HEADER_FILL, border=hb)
        ws.column_dimensions[get_column_letter(c_detail0 + i)].width = w
    _cell(ws, 2, c_abs0, f"Cum. Till {qlabel(*from_qindex(qindex(*start_q) - 1))}", f_head, wrap=True, fill=HEADER_FILL, border=hb)
    ws.column_dimensions[get_column_letter(c_abs0)].width = 10
    for j, (y, q) in enumerate(qcols):
        star = "*" if (y, q) == ongoing else ""
        _cell(ws, 2, c_abs_q0 + j, qlabel(y, q) + star, f_head, wrap=True, fill=HEADER_FILL, border=hb)
        _cell(ws, 2, c_price0 + j, qlabel(y, q), f_head, wrap=True, fill=HEADER_FILL, border=hb)
        ws.column_dimensions[get_column_letter(c_abs_q0 + j)].width = 9
        ws.column_dimensions[get_column_letter(c_price0 + j)].width = 9
    ws.row_dimensions[2].height = 47.25
    ws.column_dimensions["A"].width = 4

    # ---- data
    bb = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    r = 3
    if not shown:
        _cell(ws, r, c_detail0, "No lead has been analysed yet", f_body, align="left")
    for g, rows, letter in shown:
        if combined:
            band = PatternFill("solid", fgColor=g.get("fill") or "E3E3E3")
            c = _cell(ws, r, c_detail0, _clean(g["label"]), f_title, align="left", fill=band)
            link = maps_url(g.get("lat"), g.get("lon"))
            if link:
                c.hyperlink = link
                c.font = Font(name=fname, size=9, bold=True, color="0563C1", underline="single")
            ws.merge_cells(start_row=r, start_column=c_detail0, end_row=r, end_column=c_abs0 - 1)
            ws.row_dimensions[r].height = 21
            r += 1
        for lay in rows:
            fill = ALT_FILL if r % 2 == 0 else None
            if letter.get(lay.id):
                _cell(ws, r, 1, letter[lay.id], f_title)
            for i, (_, attr, fmt, align, _) in enumerate(DETAIL_COLS):
                v = getattr(lay, attr, None)
                if v in (None, ""):
                    v = None
                c = _cell(ws, r, c_detail0 + i, v, f_body, fmt=fmt, align=align, fill=fill, border=bb)
                if attr == "project_name" and v:
                    link = maps_url(getattr(lay, "lat", None), getattr(lay, "lon", None))
                    if link:
                        c.hyperlink = link
                        c.font = f_link
            units = (lay.metrics or {}).get("units", {})
            ppsf = (lay.metrics or {}).get("ppsf", {})
            cum = sum(n for k, n in units.items() if qindex(*_pk(k)) < qindex(*start_q))
            _cell(ws, r, c_abs0, cum if cum else empty, f_body, fmt="#,##0", fill=fill, border=bb)
            for j, (y, q) in enumerate(qcols):
                k = qkey(y, q)
                n = units.get(k)
                _cell(ws, r, c_abs_q0 + j, n if n else empty, f_body, fmt="#,##0", fill=fill, border=bb)
                p = ppsf.get(k)
                _cell(ws, r, c_price0 + j, round(p) if p else empty, f_body, fmt="#,##0", fill=fill, border=bb)
            r += 1
    ws.freeze_panes = f"{get_column_letter(c_detail0 + 2)}3"

    named = [(_lead_name(g) if combined else "", l) for g in groups for l in g["layouts"] if l.enabled or not combined]
    _months_sheet(wb, shown, settings, fname, combined, today)
    _land_sheet(wb, groups, fname, combined)
    _locations_sheet(wb, shown, fname, combined)
    _entries_sheet(wb, named, entries_by_layout, fname, combined, own)
    _sources_sheet(wb, named, fname, combined)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _clean(v: Any) -> str:
    return ILLEGAL_CHARACTERS_RE.sub("", str(v or ""))


def _lead_name(g: dict[str, Any]) -> str:
    return _clean(g.get("short") or g["label"])


def _pk(k: str) -> tuple[int, int]:
    y, q = k.split("-Q")
    return int(y), int(q)


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _sheet_header(ws, headers: list[str], fname: str) -> None:
    f = Font(name=fname, size=9, bold=True, color="FFFFFF")
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font, c.fill = f, HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = max(11, min(40, len(h) + 4))
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"


MONTHS = 24


def _months_sheet(wb: Workbook, shown: list[tuple[dict[str, Any], list[Any], dict[str, str]]], settings: dict[str, Any], fname: str, combined: bool, today: date) -> None:
    """Plots sold in every nearby layout, month by month, the latest months first. EC prices are shown by quarter only, in the main sheet."""
    ws = wb.create_sheet("Sold by month")
    last = month_index(month_key(today))
    months = [last - i for i in range(MONTHS)]
    names = [date(x // 12, x % 12 + 1, 1).strftime("%b-%y") for x in months]
    window = int(settings.get("leads.pace_months", 12))
    head = (["Lead"] if combined else []) + ["On map", "Layout", "Km", "Registered on", "Plots", "Sold so far", f"Sold per month (first {window} months)"]
    _sheet_header(ws, head + [f"{n}\nsold" for n in names], fname)
    body, bold = Font(name=fname, size=9), Font(name=fname, size=9, bold=True)
    r = 2
    for g, rows, letter in shown:
        peers = [l for l in rows if l.role != "subject"]
        speed = pace.nearby(peers, today, window)
        for l in peers:
            m = l.metrics or {}
            known = bool(m) and not m.get("no_data")
            units = m.get("months") or {}
            other = bool(getattr(l, "other_key", ""))  # not on TNRERA's list (others.py)
            sold = "Price only" if other and not l.survey_numbers else "No EC yet" if not known else f"{m.get('total_sold', 0)} (not sure)" if m.get("unsure") else m.get("total_sold", 0)
            vals = ([_lead_name(g)] if combined else []) + [letter.get(l.id, ""), l.project_name + (" (not in TNRERA)" if other else ""), getattr(l, "distance_km", None), date.fromisoformat(m["since"]) if m.get("since") else l.launch_date, l.launched_units,
                                                             sold, speed["per_layout"].get(l.id)]
            vals += [units.get(month_from(x)) for x in months]
            for i, v in enumerate(vals, start=1):
                c = ws.cell(row=r, column=i, value=v)
                c.font = body
                c.number_format = "dd-mmm-yyyy" if isinstance(v, date) else "#,##0.##" if isinstance(v, float) else "#,##0"
                c.alignment = Alignment(horizontal="left" if head[i - 1:i] in (["Lead"], ["Layout"]) else "center")
            r += 1
        if speed["each"]:
            ws.cell(row=r, column=(3 if combined else 2), value=f"Average nearby layout: {speed['each']:.1f} plots a month in its first {window} months").font = bold
            if combined:
                ws.cell(row=r, column=1, value=_lead_name(g)).font = body
            r += 1
    for i, w in enumerate(([30] if combined else []) + [9, 40, 8, 14, 8, 13, 15], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = f"{get_column_letter(4 if combined else 3)}2"


def _land_sheet(wb: Workbook, groups: list[dict[str, Any]], fname: str, combined: bool) -> None:
    """Each lead's own land at the nearby speed: plots sold, price and profit, month by month. Nothing when no lead has one."""
    lands = [(g, p) for g in groups if (p := g.get("pace") or {}).get("plan")]
    if not lands:
        return
    ws = wb.create_sheet("This land by month")
    head = (["Lead"] if combined else []) + ["Month", "Plots sold", "Plots sold so far", "Plot price (INR/sqft)", "Profit so far (%)"]
    _sheet_header(ws, head, fname)
    body, bold = Font(name=fname, size=9), Font(name=fname, size=9, bold=True)
    r = 2
    for g, p in lands:
        lead = [_lead_name(g)] if combined else []
        ws.cell(row=r, column=1, value=(lead[0] + ": " if lead else "") + pace.sentence(p)).font = bold
        r += 1
        for x in p["plan"]:
            for i, v in enumerate(lead + [x["n"], x["sold"], x["total"], x["price"], x["profit"]], start=1):
                c = ws.cell(row=r, column=i, value=v)
                c.font, c.alignment = body, Alignment(horizontal="left" if combined and i == 1 else "center")
                c.number_format = "0.0" if i == len(head) else "#,##0"
            r += 1
        if p["months"] > len(p["plan"]):
            ws.cell(row=r, column=1, value=f"... and so on until month {p['months']}").font = body
            r += 1
    for i, w in enumerate(([30] if combined else []) + [9, 12, 18, 20, 18], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _locations_sheet(wb: Workbook, shown: list[tuple[dict[str, Any], list[Any], dict[str, str]]], fname: str, combined: bool) -> None:
    ws = wb.create_sheet("Locations")
    _sheet_header(ws, (["Lead"] if combined else []) + ["On map", "Name", "Km from the lead", "Latitude", "Longitude", "Location link"], fname)
    body, link_font = Font(name=fname, size=9), Font(name=fname, size=9, color="0563C1", underline="single")
    r = 2
    for g, rows, letter in shown:
        lead = _lead_name(g)
        lines = [("Lead", lead or "Subject land", 0, g.get("lat"), g.get("lon"))]
        lines += [(letter.get(l.id, ""), l.project_name, getattr(l, "distance_km", None), getattr(l, "lat", None), getattr(l, "lon", None)) for l in rows if l.role != "subject"]
        for on_map, name, km, lat, lon in lines:
            vals = ([lead] if combined else []) + [on_map, name, km, lat, lon, maps_url(lat, lon) or "No location known"]
            for i, v in enumerate(vals, start=1):
                ws.cell(row=r, column=i, value=v).font = body
            if maps_url(lat, lon):
                c = ws.cell(row=r, column=len(vals))
                c.hyperlink, c.font = maps_url(lat, lon), link_font
            r += 1
    widths = ([44] if combined else []) + [9, 44, 16, 12, 12, 52]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _entries_sheet(wb: Workbook, layouts: list[tuple[str, Any]], entries: dict[str, list[Any]], fname: str, combined: bool,
                   own: dict[str, str] | None = None) -> None:
    ws = wb.create_sheet("Plots sold (EC)" if combined else "EC entries")
    headers = ["Layout", "Sr", "Document", "Registered", "Nature", "Seller(s)", "Seller(s) EN", "Buyer(s)", "Buyer(s) EN",
               "Consideration (INR)", "Market value (INR)", "Property", "Plot no.", "Area (sqft)", "INR / sqft",
               "First sale", "Village", "Survey / extent", "Layout (in deed)", "Prior docs"] + (["About"] if own is not None else [])
    x = 1 if combined else 0  # the Lead column in front
    _sheet_header(ws, (["Lead"] if combined else []) + headers, fname)
    body = Font(name=fname, size=9)
    r = 2
    for lead, lay in layouts:
        for e in sorted(entries.get(lay.id, []), key=lambda x: (own is not None and x.id not in own, x.reg_date or date.min, x.serial)):
            vals = [lay.project_name, e.serial, e.doc_no, e.reg_date, e.nature, "; ".join(e.executants or []),
                    "; ".join(e.executants_en or []), "; ".join(e.claimants or []), "; ".join(e.claimants_en or []),
                    e.consideration, e.market_value, e.property_type, ", ".join(e.plot_nos or []), e.area_sqft,
                    e.price_per_sqft, "Yes" if e.is_first_sale else "", e.village, e.survey_extent, e.layout_name,
                    ", ".join(e.pr_numbers or [])]
            if own is not None:
                vals.append("This layout" if e.id in own else "Other, same survey number")
            if combined:
                ws.cell(row=r, column=1, value=lead).font = body
            for i, v in enumerate(vals, start=1):
                c = ws.cell(row=r, column=i + x, value=v)
                c.font = body
                if i == 4:
                    c.number_format = "dd-mmm-yyyy"
                if i in (10, 11, 14, 15):
                    c.number_format = "#,##0"
            r += 1
    widths = {"Lead": 30, "Layout": 36, "Nature": 16, "Seller(s)": 32, "Seller(s) EN": 32, "Buyer(s)": 32, "Buyer(s) EN": 32, "Survey / extent": 30, "Layout (in deed)": 30, "About": 24}
    for i, h in enumerate((["Lead"] if combined else []) + headers, start=1):
        if h in widths:
            ws.column_dimensions[get_column_letter(i)].width = widths[h]
    ws.auto_filter.ref = ws.dimensions


def _sources_sheet(wb: Workbook, layouts: list[tuple[str, Any]], fname: str, combined: bool) -> None:
    ws = wb.create_sheet("Sources")
    _sheet_header(ws, (["Lead"] if combined else []) + ["Layout", "Field", "Source", "Confidence", "Link / note"], fname)
    body = Font(name=fname, size=9)
    r = 2
    for lead, lay in layouts:
        lines = [[lay.project_name, field, p.get("source", ""), p.get("confidence"), p.get("url") or p.get("note") or ""]
                 for field, p in sorted((lay.provenance or {}).items())]
        if lay.notes:
            lines.append([lay.project_name, "notes", None, None, lay.notes])
        for vals in lines:
            for i, v in enumerate(([lead] if combined else []) + vals, start=1):
                if v is not None:
                    ws.cell(row=r, column=i, value=v).font = body
            r += 1
    for i, w in enumerate(([30] if combined else []) + [36, 18, 14, 12, 60], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
