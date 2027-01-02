"""Which periods of a layout's EC are missing, and why: so a year without sales is never taken for a year nobody searched."""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from ..models import ECTask, Layout
from . import ec_dates as D
from .tnreginet import LIMIT_RE, NO_DATA_RE

ONE = timedelta(days=1)
OPEN = ("pending", "running", "captcha")


def no_portal_data(t: ECTask) -> bool:
    """The portal has no computer records for this village and period: an answer, but not 'no sales'."""
    return t.status == "empty" and (t.message or "").startswith("No portal data")


def reason(t: ECTask) -> str:
    """Why a search brought nothing, in plain words."""
    m = (t.message or "").strip()
    low = m.lower()
    if t.status == "skipped":
        return "Nobody typed the CAPTCHA in time" if "in time" in low else "The CAPTCHA was skipped"
    if t.status in OPEN:
        return "Not searched yet"
    if "limit of" in low and ("a day" in low or LIMIT_RE.search(m)):
        return "The portal's searches for the day were used up"
    if "more than 200" in low:
        return "More than 200 entries, even in short periods"
    if "captcha rejected" in low:
        return "The CAPTCHA was typed wrong too often"
    if "could not parse" in low:
        return "The EC was downloaded but could not be read"
    if "could not add survey" in low:
        return "The portal did not accept a survey number"
    if low.startswith("the portal has no computer records for"):
        return m.split(". ")[0]
    return "The portal did not answer"


def why_nothing(tasks: Iterable[ECTask]) -> str:
    """Why a whole run brought no EC: the reason most of its searches have. 'nobody typed the CAPTCHA in time (4 of 5 searches)'."""
    why = Counter(reason(t) for t in tasks if t.status not in ("done", "empty", "split"))
    if not why:
        return "nothing was searched"
    most, n = why.most_common(1)[0]
    total = sum(why.values())
    return most[:1].lower() + most[1:] + (f" ({n} of {total} searches)" if n < total else "" if total == 1 else f" (all {total} searches)")


def gaps(tasks: Iterable[ECTask], since: date | None = None) -> list[dict[str, Any]]:
    """[{start, end, why, retry, sales}] for one layout, newest first. retry = running it again can bring it. sales = the layout was
    already registered (`since`) at that time, so sold plots may be missing; otherwise it is only the land's older history."""
    tasks = [t for t in tasks if not (t.signature or "").startswith("upload-")]
    kids: dict[str, list[ECTask]] = {}
    for t in tasks:
        kids.setdefault(t.parent_id or "", []).append(t)
    known = {t.id for t in tasks}
    found: dict[tuple[date, date, str], dict[str, Any]] = {}

    def add(a: date | None, b: date | None, why: str, retry: bool) -> None:
        if a and b and b >= a:
            found.setdefault((a, b, why), {"start": a.isoformat(), "end": b.isoformat(), "why": why, "retry": retry,
                                          "sales": since is None or b >= since})

    def asked_end(t: ECTask) -> date | None:
        if t.req_end:
            return D.parse(t.req_end)
        if t.parent_id in known:
            return None  # a part made before this was recorded: its end is the next part's start
        tree, when = [t], [t.searched_at]
        while tree:
            tree = [k for x in tree for k in kids.get(x.id, [])]
            when += [k.searched_at for k in tree]
        last = max((w for w in when if w), default=None)
        return last.date() - ONE if last else None

    for t in tasks:
        a, b = D.parse(t.start_date), D.parse(t.end_date)
        want_a, want_b = D.parse(t.req_start) or a, asked_end(t) or b
        if no_portal_data(t):
            add(want_a, want_b, "The portal has no computer records for this village and period", False)
            continue
        if t.status == "empty" and (t.message or "").startswith("Not searched"):
            add(a, b, "The older land history is switched off in Settings", False)
            continue
        if t.status not in ("done", "empty", "split"):
            add(a, b, reason(t), True)
        if a and want_a and a > want_a + ONE:
            add(want_a, a - ONE, f"The portal's records for this village start on {D.fmt(a)}", False)
        if b and want_b and b < want_b - ONE:
            add(b + ONE, want_b, f"The portal's records for this village end on {D.fmt(b)}", False)
    return sorted(found.values(), key=lambda g: (g["end"], g["start"]), reverse=True)


def old_no_data(t: ECTask) -> bool:
    """Saved as failed before this answer of the portal was understood."""
    return t.status == "failed" and bool(NO_DATA_RE.search(t.message or ""))


def of_layout(lay: Layout, tasks: Iterable[ECTask]) -> list[dict[str, Any]]:
    since = D.parse((lay.metrics or {}).get("since")) or lay.launch_date  # its registration, else its launch
    return gaps([t for t in tasks if t.layout_id == lay.id], since)
