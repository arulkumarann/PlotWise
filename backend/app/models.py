"""ORM models. Plain SQL types + generic JSON so the schema ports to Postgres unchanged."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def uid() -> str:
    return uuid.uuid4().hex[:12]


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Analysis(Base):
    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(200))
    subject_name: Mapped[str] = mapped_column(String(200), default="")
    subject_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    subject_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    radius_km: Mapped[float] = mapped_column(Float, default=10.0)
    # draft | preparing | plan_ready | running | review | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), default="draft")
    stage: Mapped[str] = mapped_column(String(24), default="")
    stage_progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0..1 inside the stage
    progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0..1 overall
    overrides: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # per-analysis settings
    error: Mapped[str] = mapped_column(Text, default="")
    # A restart of the server in the middle of the work: it goes on by itself, but not for ever if it is the work that stops the server.
    then_run: Mapped[bool] = mapped_column(Boolean, default=False)  # started from a lead: the searches follow the preparation
    restarts: Mapped[int] = mapped_column(Integer, default=0)  # restarts since it last finished or was started by hand
    # what websites ask for plots around the subject: {median, low, high, n, sites, listings:[{ppsf,sqft,total,place,site,url}], places, at}
    area_price: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Layout(Base):
    __tablename__ = "layouts"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10), default="peer")  # peer | subject
    sort: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual | rera | gemini | cmda | web
    status: Mapped[str] = mapped_column(String(16), default="new")

    # --- Excel columns B..R (all editable in the UI) ---
    developer: Mapped[str] = mapped_column(String(200), default="")
    project_name: Mapped[str] = mapped_column(String(200), default="")
    phase: Mapped[str] = mapped_column(String(40), default="-")
    city: Mapped[str] = mapped_column(String(80), default="")
    region: Mapped[str] = mapped_column(String(80), default="")
    micro_market: Mapped[str] = mapped_column(String(120), default="")
    project_type: Mapped[str] = mapped_column(String(40), default="Plots")
    current_status: Mapped[str] = mapped_column(String(40), default="")
    launched_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)
    launched_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unsold_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_size_range: Mapped[str] = mapped_column(String(60), default="")
    launch_bsp: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_bsp: Mapped[str] = mapped_column(String(60), default="")
    absorbed_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    launch_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    completion_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # --- location / identity ---
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    village: Mapped[str] = mapped_column(String(120), default="")
    taluk: Mapped[str] = mapped_column(String(120), default="")
    district: Mapped[str] = mapped_column(String(120), default="")
    rera_no: Mapped[str] = mapped_column(String(80), default="")
    other_key: Mapped[str] = mapped_column(String(200), default="")  # a layout that is not on TNRERA's list (OtherLayout)
    survey_numbers: Mapped[list[str]] = mapped_column(JSON, default=list)

    # EC search plan: [{zone,district,sro,village,surveys:[...],confidence,note}]
    plan: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # per-field provenance: {"developer": {"source":"rera","url":"...","confidence":0.9}}
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # computed (read-only)


class ECTask(Base):
    """One EC search on TNREGINET: one SRO, up to 3 villages, several survey numbers."""

    __tablename__ = "ec_tasks"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    layout_id: Mapped[str] = mapped_column(ForeignKey("layouts.id", ondelete="CASCADE"), index=True)
    zone: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    sro: Mapped[str] = mapped_column(String(80), default="")
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # [{village,survey,sub}]
    start_date: Mapped[str] = mapped_column(String(16), default="")
    end_date: Mapped[str] = mapped_column(String(16), default="")
    signature: Mapped[str] = mapped_column(String(40), default="")  # hash of the search spec; reuse if unchanged
    # pending | running | captcha | done | empty | failed | skipped | split
    status: Mapped[str] = mapped_column(String(12), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    pdf_path: Mapped[str] = mapped_column(String(300), default="")
    html_path: Mapped[str] = mapped_column(String(300), default="")
    entry_count: Mapped[int] = mapped_column(Integer, default=0)
    # A search with more than 200 entries (which the portal only offers by email) becomes status `split`: its period is searched in
    # shorter parts instead, each its own row pointing back here.
    parent_id: Mapped[str] = mapped_column(String(16), default="")
    part: Mapped[str] = mapped_column(String(60), default="")  # shown with the CAPTCHA, e.g. "recent sales" / "older history"
    vtype: Mapped[str] = mapped_column(String(16), default="")
    req_start: Mapped[str] = mapped_column(String(16), default="")  # the start asked for; start_date becomes what the portal accepted
    req_end: Mapped[str] = mapped_column(String(16), default="")  # the end asked for, likewise
    searched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CaptchaRequest(Base):
    __tablename__ = "captchas"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    analysis_id: Mapped[str] = mapped_column(String(16), index=True)
    task_id: Mapped[str] = mapped_column(String(16), default="")
    kind: Mapped[str] = mapped_column(String(16), default="tnreginet")
    label: Mapped[str] = mapped_column(String(300), default="")
    image_b64: Mapped[str] = mapped_column(Text, default="")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending|solved|refresh|skipped|expired|renewed
    answer: Mapped[str] = mapped_column(String(40), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ECEntry(Base):
    __tablename__ = "ec_entries"
    __table_args__ = (Index("ix_ec_entries_layout", "layout_id"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    analysis_id: Mapped[str] = mapped_column(ForeignKey("analyses.id", ondelete="CASCADE"), index=True)
    layout_id: Mapped[str] = mapped_column(String(16))
    task_id: Mapped[str] = mapped_column(String(16), default="")
    serial: Mapped[int] = mapped_column(Integer, default=0)
    doc_no: Mapped[str] = mapped_column(String(40), default="")
    doc_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    nature: Mapped[str] = mapped_column(String(80), default="")
    reg_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    exec_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    executants: Mapped[list[str]] = mapped_column(JSON, default=list)
    claimants: Mapped[list[str]] = mapped_column(JSON, default=list)
    executants_en: Mapped[list[str]] = mapped_column(JSON, default=list)
    claimants_en: Mapped[list[str]] = mapped_column(JSON, default=list)
    consideration: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    property_type: Mapped[str] = mapped_column(String(60), default="")
    village: Mapped[str] = mapped_column(String(120), default="")
    survey_extent: Mapped[str] = mapped_column(Text, default="")
    area_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)
    plot_nos: Mapped[list[str]] = mapped_column(JSON, default=list)
    layout_name: Mapped[str] = mapped_column(String(160), default="")
    pr_numbers: Mapped[list[str]] = mapped_column(JSON, default=list)
    price_per_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_first_sale: Mapped[bool] = mapped_column(Boolean, default=False)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)  # user changed is_first_sale
    remarks: Mapped[str] = mapped_column(Text, default="")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(String(16), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)
    stage: Mapped[str] = mapped_column(String(24), default="")
    level: Mapped[str] = mapped_column(String(8), default="info")  # info|warn|error|ok
    message: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)


class GeoVillage(Base):
    """Cached TNREGINET registration geography (zone > district > SRO > village)."""

    __tablename__ = "geo_villages"
    __table_args__ = (Index("ix_geo_name", "village_norm"), Index("ix_geo_sro", "sro_id"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(String(10))
    zone: Mapped[str] = mapped_column(String(80))
    district_id: Mapped[str] = mapped_column(String(10))
    district: Mapped[str] = mapped_column(String(80))
    sro_id: Mapped[str] = mapped_column(String(16))
    sro: Mapped[str] = mapped_column(String(80))
    village_id: Mapped[str] = mapped_column(String(16))
    village: Mapped[str] = mapped_column(String(120))
    village_norm: Mapped[str] = mapped_column(String(120))


class ReraProject(Base):
    """Cache of TNRERA's public registered-layout list."""

    __tablename__ = "rera_projects"
    __table_args__ = (Index("ix_rera_name", "name_norm"),)

    reg_no: Mapped[str] = mapped_column(String(60), primary_key=True)
    reg_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    promoter: Mapped[str] = mapped_column(Text, default="")
    project_name: Mapped[str] = mapped_column(String(300), default="")
    name_norm: Mapped[str] = mapped_column(String(300), default="")
    plots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    survey_numbers: Mapped[list[str]] = mapped_column(JSON, default=list)
    village: Mapped[str] = mapped_column(String(160), default="")
    taluk: Mapped[str] = mapped_column(String(160), default="")
    district: Mapped[str] = mapped_column(String(160), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(60), default="")
    completion_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")


class OtherLayout(Base):
    """A layout that is not on TNRERA's list: approved by CMDA (the planning authority for Chennai), or named on property websites.
    See services/others.py. `rera_no` is set when it turned out to be on TNRERA's list after all; it is then not used from here."""

    __tablename__ = "other_layouts"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)  # 'cmda:20/2024', 'web:senthil garden:gerugambakkam'
    source: Mapped[str] = mapped_column(String(10), index=True)  # cmda | web
    no: Mapped[str] = mapped_column(String(80), default="")  # CMDA's approval or file number
    name: Mapped[str] = mapped_column(String(200), default="")
    developer: Mapped[str] = mapped_column(String(200), default="")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved: Mapped[date | None] = mapped_column(Date, nullable=True)
    body: Mapped[str] = mapped_column(String(120), default="")  # the local body CMDA names, such as 'Kundrathur PU'
    village: Mapped[str] = mapped_column(String(160), default="")
    taluk: Mapped[str] = mapped_column(String(160), default="")
    district: Mapped[str] = mapped_column(String(160), default="")
    plots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extent_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)
    survey_numbers: Mapped[list[str]] = mapped_column(JSON, default=list)
    inside: Mapped[bool] = mapped_column(Boolean, default=False)  # only divides plots of a layout approved before
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)  # worked out from TNRERA's layouts of the same village
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    about_km: Mapped[float | None] = mapped_column(Float, nullable=True)  # how far off that position may be
    rera_no: Mapped[str] = mapped_column(String(80), default="")
    same_as: Mapped[str] = mapped_column(String(200), default="")  # the same layout under another key
    seen: Mapped[int] = mapped_column(Integer, default=0)  # on how many websites its name stands
    url: Mapped[str] = mapped_column(Text, default="")
    urls: Mapped[list[str]] = mapped_column(JSON, default=list)
    price: Mapped[str] = mapped_column(String(40), default="")  # what its own adverts ask per sqft, '6500-7200'
    price_url: Mapped[str] = mapped_column(Text, default="")
    tries: Mapped[int] = mapped_column(Integer, default=0)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class VillageSearch(Base):
    """When the websites were last searched for layouts of a village."""

    __tablename__ = "village_searches"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    village: Mapped[str] = mapped_column(String(160), default="")
    found: Mapped[int] = mapped_column(Integer, default=0)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)


# ---------------------------------------------------------------- WhatsApp receiver (Phase 1)
class WebhookEvent(Base):
    """Every webhook body exactly as received (raw text), before any parsing, so a parser fix can replay it."""

    __tablename__ = "wa_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    fields: Mapped[str] = mapped_column(String(200), default="")  # comma list of change fields in the body
    note: Mapped[str] = mapped_column(Text, default="")  # e.g. history progress, account_update event name
    raw: Mapped[str] = mapped_column(Text, default="")
    parsed: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str] = mapped_column(Text, default="")


class WaContact(Base):
    __tablename__ = "wa_contacts"

    wa_id: Mapped[str] = mapped_column(String(40), primary_key=True)  # digits with country code
    profile_name: Mapped[str] = mapped_column(String(200), default="")  # the name they set on WhatsApp
    book_name: Mapped[str] = mapped_column(String(200), default="")  # the name in the phone's address book
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class WaMessage(Base):
    __tablename__ = "wa_messages"
    __table_args__ = (Index("ix_wa_msg_contact", "contact", "ts"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    key: Mapped[str] = mapped_column(String(160), unique=True)  # wamid; makes a re-delivery or replay harmless
    contact: Mapped[str] = mapped_column(String(80), index=True)  # the other party: digits with country code
    contact_name: Mapped[str] = mapped_column(String(200), default="")
    direction: Mapped[str] = mapped_column(String(3), default="in")  # in = from the sender, out = typed on Subham's phone
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    source: Mapped[str] = mapped_column(String(10), default="webhook")  # webhook | history | echo
    type: Mapped[str] = mapped_column(String(20), default="text")
    text: Mapped[str] = mapped_column(Text, default="")
    media_id: Mapped[str] = mapped_column(String(200), default="")
    media_mime: Mapped[str] = mapped_column(String(80), default="")
    media_status: Mapped[str] = mapped_column(String(10), default="none")  # none | pending | ok | expired | placeholder | failed
    media_key: Mapped[str] = mapped_column(String(300), default="")  # where the downloaded file is stored (the bucket key)
    media_bytes: Mapped[int] = mapped_column(Integer, default=0)
    media_sha256: Mapped[str] = mapped_column(String(80), default="")
    media_tries: Mapped[int] = mapped_column(Integer, default=0)
    media_error: Mapped[str] = mapped_column(String(300), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    extract_status: Mapped[str] = mapped_column(String(8), default="pending")  # for the lead extractor (next step)


# ---------------------------------------------------------------- Leads (Phase 1: WhatsApp messages -> one row per land offer)
class Lead(Base):
    """One land offer found in a WhatsApp conversation: the client's lead-sheet columns, plus its EC analysis and class.

    A sender can make several offers (several rows). `edited` lists the fields a person changed by hand: a later
    re-extraction never overwrites those.
    """

    __tablename__ = "leads"
    __table_args__ = (Index("ix_leads_class", "lead_class"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    contact: Mapped[str] = mapped_column(String(80), index=True)  # the sender's WhatsApp number (digits)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)
    first_msg_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_msg_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # --- the lead-sheet columns
    mediator_name: Mapped[str] = mapped_column(String(200), default="")
    mobile: Mapped[str] = mapped_column(String(40), default="")
    party_type: Mapped[str] = mapped_column(String(12), default="Mediator")  # Mediator | Owner
    mode: Mapped[str] = mapped_column(String(12), default="")  # Outbound (Subham wrote first) | Inbound
    deal_type: Mapped[str] = mapped_column(String(4), default="")  # OR (outright) | JV (joint venture) | "" unknown
    land_extent: Mapped[str] = mapped_column(String(80), default="")  # as stated: "1.25 acres", "8 grounds"
    place: Mapped[str] = mapped_column(String(120), default="")  # the village or area: with the size it is what the lead is called
    land_details: Mapped[str] = mapped_column(Text, default="")  # place, landmark, road name, remarks
    road_width: Mapped[str] = mapped_column(String(60), default="")
    frontage: Mapped[str] = mapped_column(String(60), default="")
    price_terms: Mapped[str] = mapped_column(Text, default="")  # outright price, or JV ratio and advance, as stated
    pin_url: Mapped[str] = mapped_column(String(500), default="")
    vc_remarks: Mapped[str] = mapped_column(Text, default="")  # typed in the app, never from chat
    meeting_schedule: Mapped[str] = mapped_column(String(200), default="")  # typed in the app, never from chat
    notes: Mapped[str] = mapped_column(Text, default="")

    # --- numbers the code works out from the extracted fields (these feed the classification)
    extent_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)
    ask_per_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)  # OR: asking land price per sqft
    landowner_share_pct: Mapped[float | None] = mapped_column(Float, nullable=True)  # JV: the landowner's share of the plots
    advance_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    pin_source: Mapped[str] = mapped_column(String(16), default="")  # whatsapp_pin | link | text | manual
    pin_options: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, default=list, nullable=True)  # several locations were sent together: [{lat, lon, url}] to choose from

    # --- EC analysis and class
    analysis_id: Mapped[str] = mapped_column(String(16), default="", index=True)
    # none | no_pin | queued | preparing | running | review | failed
    ec_status: Mapped[str] = mapped_column(String(12), default="none")
    ec_note: Mapped[str] = mapped_column(Text, default="")
    ec_hold: Mapped[bool] = mapped_column(Boolean, default=False)  # a person deleted its analysis: in automatic mode it waits until somebody presses Run
    lead_class: Mapped[str] = mapped_column(String(8), default="")  # good | mid | bad | "" (not classified)
    class_by: Mapped[str] = mapped_column(String(8), default="")  # auto | manual
    class_reason: Mapped[str] = mapped_column(Text, default="")
    class_metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    classified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # --- bookkeeping
    archived: Mapped[bool] = mapped_column(Boolean, default=False)  # hidden from the lists (junk, or done with); never re-created
    offer_count: Mapped[int] = mapped_column(Integer, default=1)  # how many times this same offer was sent
    msg_count: Mapped[int] = mapped_column(Integer, default=0)
    evidence: Mapped[list[str]] = mapped_column(JSON, default=list)  # wa_messages ids the fields were read from
    edited: Mapped[list[str]] = mapped_column(JSON, default=list)  # fields changed by hand
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extract_model: Mapped[str] = mapped_column(String(60), default="")


class LeadLog(Base):
    """What the lead machinery is doing, in plain words, for the Activity log page (reading chats, saving media, pins, EC runs)."""

    __tablename__ = "lead_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="system")  # read | media | pin | ec | system
    level: Mapped[str] = mapped_column(String(8), default="info")  # info | ok | warn | error
    message: Mapped[str] = mapped_column(Text, default="")
    ref: Mapped[str] = mapped_column(String(16), default="")  # a lead id, so a line can link to its lead


class LeadDeleted(Base):
    """What is left of a lead you deleted: just enough to recognise the same offer, so reading the old chat again does not bring it back.
    It returns only if the sender offers that land again in a new message."""

    __tablename__ = "leads_deleted"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=uid)
    contact: Mapped[str] = mapped_column(String(80), index=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    evidence: Mapped[list[str]] = mapped_column(JSON, default=list)
    edited: Mapped[list[str]] = mapped_column(JSON, default=list)
    land_details: Mapped[str] = mapped_column(Text, default="")
    deal_type: Mapped[str] = mapped_column(String(4), default="")
    extent_sqft: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)


class ShareLink(Base):
    """A public link to one of the two Excels: a long random address that opens without signing in, until it is renewed or turned off."""

    __tablename__ = "share_links"

    kind: Mapped[str] = mapped_column(String(16), primary_key=True)  # leads | final
    token: Mapped[str] = mapped_column(String(64), default="", index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
