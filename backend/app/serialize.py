from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable


def row(obj: Any, exclude: Iterable[str] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in obj.__table__.columns:
        if c.name in exclude:
            continue
        v = getattr(obj, c.name)
        if isinstance(v, (datetime, date)):
            v = v.isoformat()
        out[c.name] = v
    return out


def rows(objs: Iterable[Any], exclude: Iterable[str] = ()) -> list[dict[str, Any]]:
    return [row(o, exclude) for o in objs]
