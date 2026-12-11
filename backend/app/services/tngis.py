"""TNGIS (Tamil Nilam GI Viewer) survey-number lookup.

TNGIS needs a registered account and its parcel-lookup API is not public. Rather than guess at an
unverified login/parcel flow (a wrong guess can lock the account), this adapter stays inert until a
recorded flow exists at data/tngis_flow.json. Record it once with:

    python -m app.tools.tngis_probe

which opens the viewer in a visible browser so you can sign in and click a parcel yourself while
the network calls (never cookies or passwords) are written to data/tngis_probe.json.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..config import env


@dataclass
class TngisResult:
    surveys: list[str] = field(default_factory=list)
    note: str = ""
    ok: bool = False


def flow_path():
    return env().data_dir / "tngis_flow.json"


def status() -> dict[str, object]:
    return {"credentials": env().has_tngis, "calibrated": flow_path().exists()}


def lookup_surveys(village: str, taluk: str, district: str, lat: float | None, lon: float | None) -> TngisResult:
    if not env().has_tngis:
        return TngisResult(note="TNGIS credentials are not set in .env")
    if not flow_path().exists():
        return TngisResult(note="TNGIS adapter is not calibrated yet (run python -m app.tools.tngis_probe once)")
    try:
        json.loads(flow_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return TngisResult(note="data/tngis_flow.json is unreadable")
    # Replay of the recorded flow goes here once it has been captured and reviewed.
    return TngisResult(note="TNGIS flow recorded but replay is not implemented yet")
