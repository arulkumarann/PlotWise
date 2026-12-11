"""Pipeline stages, weighted overall progress and the persisted event log (drives the live UI)."""
from __future__ import annotations

import logging
from typing import Any

from .db import session_scope
from .models import Analysis, Event

# key, label, weight (percent of the overall bar)
STAGES: list[tuple[str, str, int]] = [
    ("layouts", "Layouts", 8),
    ("surveys", "Survey numbers", 10),
    ("plan", "Search plan", 7),
    ("ec_fetch", "EC search", 50),
    ("parse", "Parse ECs", 10),
    ("enrich", "Enrich", 8),
    ("analyze", "Analyse", 5),
    ("export", "Workbook", 2),
]
_TOTAL = sum(w for _, _, w in STAGES)
_ORDER = [k for k, _, _ in STAGES]


def stage_catalog() -> list[dict[str, Any]]:
    return [{"key": k, "label": label, "weight": w} for k, label, w in STAGES]


def overall(stage: str, frac: float) -> float:
    frac = max(0.0, min(1.0, frac))
    done = 0
    for k, _, w in STAGES:
        if k == stage:
            return (done + w * frac) / _TOTAL
        done += w
    return 1.0 if stage in ("done", "review") else 0.0


def emit(analysis_id: str, stage: str, message: str, level: str = "info", **data: Any) -> None:
    """Best effort: a failed log line must never fail an analysis."""
    try:
        with session_scope() as db:
            db.add(Event(analysis_id=analysis_id, stage=stage, message=message, level=level, data=data))
    except Exception:  # noqa: BLE001
        logging.getLogger("plotwise").warning("could not write event: %s", message[:120], exc_info=True)


def set_progress(
    analysis_id: str,
    stage: str | None = None,
    frac: float | None = None,
    status: str | None = None,
    error: str | None = None,
) -> None:
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        if a is None:
            return
        if stage is not None:
            a.stage = stage
        if frac is not None:
            a.stage_progress = max(0.0, min(1.0, frac))
            a.progress = overall(a.stage, a.stage_progress)
        if status is not None:
            a.status = status
        if error is not None:
            a.error = error


def mark_stage_done(analysis_id: str, stage: str) -> None:
    set_progress(analysis_id, stage, 1.0)


def stage_index(stage: str) -> int:
    return _ORDER.index(stage) if stage in _ORDER else -1
