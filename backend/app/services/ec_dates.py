"""EC search period: which dates to ask TNREGINET for, and how to fit them to what the portal accepts.

Rule: start = launch date - N years (default 15, so the land's earlier history is included);
end = yesterday (the portal rejects today), but never later than the portal's published data window for each selected village
(for example Karanai's free data ends 30-Jul-2025; asking for "today" makes the portal reject the form).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
PORTAL_MIN = date(1975, 1, 1)  # earliest date the portal's date picker allows


class NoDataWindow(Exception):
    """The requested period does not overlap the data the portal holds."""


def fmt(d: date) -> str:
    return f"{d.day:02d}-{MONTHS[d.month - 1]}-{d.year}"


def parse(s: str | None) -> date | None:
    if not s:
        return None
    s = s.strip()
    for f in ("%d-%b-%Y", "%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def norm_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def desired_window(
    launch: date | None, years_before: int, fallback_start: str, end_setting: str, today: date | None = None
) -> tuple[date, date, str]:
    """(start, end, why) before the portal's own limits are applied."""
    today = today or date.today()
    latest = today - timedelta(days=1)  # the portal treats today as a "future date": the last accepted end date is yesterday
    end = parse(end_setting) or latest
    if launch:
        start = add_years(launch, -int(years_before))
        why = f"launch {fmt(launch)} minus {int(years_before)} years"
    else:
        start = parse(fallback_start) or add_years(today, -int(years_before))
        why = "launch date unknown, used the default start date"
    return max(start, PORTAL_MIN), min(end, latest), why


# ---------------------------------------------------------------- the portal's published availability
Windows = dict[str, tuple[date | None, date | None]]
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S | re.I)
_TAGS = re.compile(r"<[^>]+>")


def parse_availability(html: str) -> Windows:
    """Parse 'Sr. No. | Village Name | Start Date | End Date' rows. A blank end date means data up to the present."""
    out: Windows = {}
    for row in _ROW.findall(html or ""):
        cells = [re.sub(r"\s+", " ", _TAGS.sub("", c)).replace("&nbsp;", " ").strip() for c in _CELL.findall(row)]
        if len(cells) < 3 or not cells[0].isdigit():
            continue
        out[norm_key(cells[1])] = (parse(cells[2]), parse(cells[3]) if len(cells) > 3 else None)
    return out


@dataclass
class Window:
    start: date
    end: date
    notes: list[str] = field(default_factory=list)


def clamp_window(start: date, end: date, villages: list[str], windows: Windows) -> Window:
    notes: list[str] = []
    for v in villages:
        w = windows.get(norm_key(v))
        if not w:
            continue
        s, e = w
        if s and start < s:
            start = s
            notes.append(f"{v}: portal data starts {fmt(s)}")
        if e and end > e:
            end = e
            notes.append(f"{v}: portal data ends {fmt(e)}")
    start = max(start, PORTAL_MIN)
    if start > end:
        raise NoDataWindow(f"requested period starts {fmt(start)} but the portal's data for these villages ends {fmt(end)}")
    return Window(start, end, notes)


# ---------------------------------------------------------------- the portal's own corrections
_BEFORE = re.compile(r"on or before\s+(\d{2})[.\-/](\d{2})[.\-/](\d{4})", re.I)
_AFTER = re.compile(r"on or after\s+(\d{2})[.\-/](\d{2})[.\-/](\d{4})", re.I)


def alert_limits(text: str) -> dict[str, date | bool | None]:
    """Read 'Please select date on or before 29.12.2017 ...' / 'Entered date is a future date' style messages."""
    def d(m: re.Match | None) -> date | None:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None

    return {"before": d(_BEFORE.search(text or "")), "after": d(_AFTER.search(text or "")),
            "future": bool(re.search(r"future date", text or "", re.I))}


def step_back(end: date) -> date:
    return end - timedelta(days=1)
