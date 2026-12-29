"""How fast plots sell around a land, month by month, and what that speed means for the land itself (pure functions).

  speed        = plots sold / months, for the average nearby layout in its own first 12 months after registration, because this land
                 would be a new layout too (an old layout with its last few plots left says nothing about that). A layout sold out
                 sooner counts only until then, and one whose EC ends sooner only as far as the EC goes.
  this land    = its plots / that speed = the months it needs to sell everything
  profit       = the whole profit % / those months = profit per month. Sold out before a year, the same profit is earned sooner.

Only layouts whose EC shows sales are used; the others are counted and shown, not hidden.

A layout's metrics say what its EC covers: `since` = registration date, `until` = last day of the EC, `partial` = a search of that period
did not finish.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Iterable

from .analytics import month_from, month_index

PLAN_ROWS = 36  # the month-by-month table stops here; the total is always given
HISTORY = 24  # calendar months shown for the nearby layouts


def _iso_month(s: str) -> int:
    return month_index(s[:7])


def nearby(layouts: Iterable[Any], today: date, window: int = 12) -> dict[str, Any]:
    window = max(1, window)
    out: dict[str, Any] = {"each": None, "layouts": 0, "no_sales": 0, "unsure": 0, "sold": 0, "window": window, "per_layout": {}, "months": []}
    span_total, seen = 0, []
    for l in layouts:
        m = l.metrics or {}
        if m.get("no_data") or "months" not in m:
            continue
        if m.get("unsure") or m.get("partial"):
            out["unsure"] += 1
            continue
        if not m.get("total_sold"):
            out["no_sales"] += 1
            continue
        first_sale = _iso_month(m["first_sale"])
        start = min(_iso_month(m["since"]) if m.get("since") else first_sale, first_sale)
        covered = _iso_month(m.get("until") or today.isoformat()) - 1  # the EC's last month is only partly covered
        sold_out = bool(l.launched_units and m["total_sold"] >= l.launched_units)
        stop = min(covered, _iso_month(m["last_sale"])) if sold_out else covered
        if stop < start:
            continue  # registered in the last weeks: no full month yet
        per = {_iso_month(k): n for k, n in (m.get("months") or {}).items()}
        end = min(start + window - 1, stop)
        sold = sum(n for k, n in per.items() if start <= k <= end)
        out["layouts"] += 1
        out["sold"] += sold
        span_total += end - start + 1
        out["per_layout"][l.id] = round(sold / (end - start + 1), 1)
        seen.append((start, stop, per, {_iso_month(k): v for k, v in (m.get("month_ppsf") or {}).items()}))
    if not span_total:
        return out
    out["each"] = round(out["sold"] / span_total, 2)
    last = max(stop for _, stop, _, _ in seen)
    for x in range(max(last - HISTORY + 1, min(s[0] for s in seen)), last + 1):  # the latest calendar months, for the table
        live = [s for s in seen if s[0] <= x <= s[1]]
        prices = [s[3][x] for s in live if s[3].get(x)]
        out["months"].append({"month": month_from(x), "sold": sum(s[2].get(x, 0) for s in live), "layouts": len(live),
                              "each": round(sum(s[2].get(x, 0) for s in live) / len(live), 1) if live else None,
                              "ppsf": round(sum(prices) / len(prices)) if prices else None})
    return out


def for_land(plots: int, monthly: dict[str, Any] | None, profit_pct: float | None, sell: float | None, target: int = 12) -> dict[str, Any]:
    """The land at the nearby speed: months to sell out, profit per month, and the same month by month."""
    each = (monthly or {}).get("each")
    if not plots or not each:
        return {"each": each, "months": None, "per_month": None, "per_year": None, "early": None, "target": target, "plan": []}
    exact = plots / each
    months = max(1, math.ceil(exact - 1e-9))
    gains = profit_pct is not None and profit_pct > 0  # a loss per month says nothing useful
    per_month = round(profit_pct / months, 1) if gains else None
    plan = []
    for i in range(1, min(months, PLAN_ROWS) + 1):
        done = plots if i == months else min(plots, round(each * i))
        plan.append({"n": i, "sold": done - (plan[-1]["total"] if plan else 0), "total": done, "price": round(sell) if sell else None,
                     "profit": round(profit_pct * done / plots, 1) if profit_pct is not None else None})
    return {"each": each, "months": months, "per_month": per_month, "per_year": round(profit_pct / months * 12) if gains else None,
            "early": months < target, "target": target, "plan": plan}


def sentence(p: dict[str, Any]) -> str:
    """'This land gives about 57 plots. Nearby layouts sold about 5.2 a month each when new, so all sell in about 11 months, before 1 year ...'"""
    if not p.get("months"):
        return ""
    n, t = p["months"], p["target"]
    span = f"{n} month{'' if n == 1 else 's'}" if n <= 36 else f"{n / 12:.0f} years"
    goal = "1 year" if t == 12 else f"{t} months"
    text = f"This land gives about {p['plots']:,} plots. Nearby layouts sold about {p['each']:.1f} a month each when new, so all sell in about {span}"
    gain = p.get("per_month")
    if n < t:
        text += f", before {goal}"
        if gain:
            text += f": {gain:g}% profit a month, a pace of about {p['per_year']}% a year"
    elif n == t:
        text += f": {gain:g}% profit a month" if gain else ""
    else:
        text += f", later than {goal}"
        if gain:
            text += f": only {gain:g}% profit a month"
    return text
