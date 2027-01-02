"""WhatsApp messages -> leads. Gemini reads one sender's chat and lists the land offers in it; everything else is plain code: units,
prices, the JV share, the map pin (lead_places.py decides which location is whose), matching an offer to a lead already stored, and
never touching a field a person edited by hand.

Nothing here sends a message. Only the stored copies of messages are read.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from difflib import SequenceMatcher
from typing import Any, Callable

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import env
from ..db import session_scope
from ..models import Lead, LeadDeleted, WaContact, WaMessage, now
from ..settings_schema import effective
from . import gemini, lead_fields as F, lead_log, lead_places, lead_text, maplink, plain

_lock = threading.Lock()
_FAIL: dict[str, float] = {}  # sender -> when the last attempt failed
RETRY_AFTER_S = 15 * 60
LAST: dict[str, Any] = {"running": False, "at": None, "error": "", "stats": {}, "total": 0, "done": 0, "current": "", "started_at": None}
_prog = threading.Lock()
_PAUSE_UNTIL = 0.0  # set when Gemini answers 'slow down' (429): every reader waits, instead of burning its retries
RATE_PAUSE_S = 65
SAME_ERROR_STOP = 5  # this many identical errors in a row and nothing read: stop the run instead of failing every sender the same way
HALT_S = 300
_HALT_UNTIL = 0.0

# fields the extractor fills; anything in lead.edited is left alone
AUTO_FIELDS = ("mediator_name", "party_type", "deal_type", "land_extent", "place", "land_details", "road_width", "frontage",
               "price_terms", "pin_url", "extent_sqft", "ask_per_sqft", "landowner_share_pct", "advance_inr", "lat", "lon", "pin_source")
EDITABLE = ("mediator_name", "mobile", "party_type", "mode", "deal_type", "land_extent", "place", "land_details", "road_width", "frontage",
            "price_terms", "pin_url", "vc_remarks", "meeting_schedule", "notes", "extent_sqft", "ask_per_sqft",
            "landowner_share_pct", "advance_inr", "lat", "lon")


# ------------------------------------------------------------------ transcript
def _line(n: int, m: WaMessage) -> str:
    who = "SUBHAM" if m.direction == "out" else "SENDER"
    when = m.ts.strftime("%d %b %Y %H:%M")
    t = m.type
    if t == "location":
        body = f"[map pin {m.lat:.6f}, {m.lon:.6f}] {m.text}".strip() if m.lat is not None and m.lon is not None else f"[map pin] {m.text}"
    elif t == "image":
        body = f"[photo] {m.text}".strip()
    elif t == "audio":
        body = "[voice note, not read]"
    elif t == "video":
        body = f"[video] {m.text}".strip()
    elif t == "document":
        body = f"[document: {m.text}]" if m.text else "[document]"
    elif t in ("media_placeholder", "unsupported"):
        body = "[media that did not arrive]"
    elif t == "sticker":
        body = "[sticker]"
    else:
        body = m.text
    return f"#{n} [{when}] {who}: {body}"


def transcript(db: Session, contact: str, limit: int) -> tuple[str, dict[int, WaMessage]]:
    msgs = db.query(WaMessage).filter_by(contact=contact).order_by(WaMessage.ts.desc(), WaMessage.created_at.desc()).limit(limit).all()
    msgs.reverse()
    by_no = {i: m for i, m in enumerate(msgs, 1)}
    text = "\n".join(_line(i, m) for i, m in by_no.items() if m.type != "sticker")
    return text[-14000:], by_no  # keep the latest part if a chat is huge


PROMPT = """You read a WhatsApp chat between SUBHAM, who buys land for a real-estate developer in Tamil Nadu, India, and one SENDER (a mediator/broker or a land owner).
Messages may be in English, Tamil or mixed (Tanglish). Numbers like #12 identify messages.

Find every DISTINCT piece of land the SENDER offers to SUBHAM. Ignore greetings, small talk and anything that is not a land offer.
If nothing is offered, return {"sender": {"name": null, "is_owner": null}, "offers": []}.

Rules:
- Fill every field the chat answers. Look for it in ALL messages of the SENDER about that land, before and after the offer: the price, size, place, road width, frontage, advance or location often comes in a message of its own. List each of those messages in evidence.
- Use only what the chat says. Never guess and never calculate: copy numbers as written and give the unit separately. Use null for anything not stated.
- Write every text field in clean, correct English: fix spelling mistakes and short forms ("11 ACER DRY LAND" -> "11 acres, dry land", "frontege 40 feets" -> "40 feet"), translate Tamil, leave out emojis and greetings. Never change, add, drop or convert a number.
- Place names: correct the spelling only when you are sure it is the same place ("Padapai" -> "Padappai"). Never replace a place by another one. When you are not sure, keep the name exactly as written.
- One offer per distinct land. A later message that corrects a price or size, or gives a total area, a location or details without naming another place, belongs to the same offer. Messages from SUBHAM are questions or negotiation, so do not read his numbers as an offer.
- Copy any Google Maps link exactly. A line like "[map pin 12.9, 80.1]" is a pin the sender dropped: give its message number in pin_message.
- One location (map pin or Maps link) belongs to one land. Messages with the same time can be listed in the wrong order, so when several lands are sent together never give one land two different locations.
- "ground", "cent", "acre", "sq yard" (sqyd) are land units and "crore"/"lakh" are money scales: give the unit and scale as words, do not convert.
- A message like "60 builder, 40 land owner" states the landowner's share outright: then landowner_share_pct is 40. Many chats are broadcast listings: still extract each distinct land listed.
- landowner_share_pct only if the chat says outright which side of a ratio belongs to the landowner. Otherwise null.

Return ONLY this JSON:
{"sender": {"name": string|null, "is_owner": true|false|null},
 "offers": [{
   "evidence": [message numbers the facts come from],
   "place": string|null,               // only the village or area the land is in, the most exact one the chat names, without district or state: "Padappai"
   "land_details": string|null,        // the place again, landmark, road name, and every remark about the land (soil, approval, title, facing, distance)
   "extent_value": number|null, "extent_unit": "acre"|"cent"|"ground"|"sqft"|"sqyd"|"sqm"|"hectare"|null, "extent_text": string|null,
   "deal_type": "OR"|"JV"|null,        // OR = outright sale, JV = joint venture / development share
   "price_text": string|null,          // the price, or ratio and advance, with the sender's numbers and units: "1.40 crore per ground"
   "price_amount": number|null, "price_scale": "crore"|"lakh"|"thousand"|"rupee"|null,
   "price_basis": "per_acre"|"per_ground"|"per_cent"|"per_sqft"|"total"|null,
   "advance_amount": number|null, "advance_scale": "crore"|"lakh"|"thousand"|"rupee"|null,
   "landowner_share_pct": number|null,
   "road_width_text": string|null, "frontage_text": string|null,
   "map_link": string|null, "pin_message": number|null,
   "confidence": number}]}

CHAT:
"""


def _ask(prompt: str, model: str) -> Any:
    text, _ = gemini._generate(prompt, model, search=False, json_mode=True, temperature=0.0)
    return gemini.extract_json(text)


# ------------------------------------------------------------------ one offer -> lead fields
def _clean(v: Any) -> str:
    return " ".join(str(v).split()) if v not in (None, "") else ""


def _num(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _trace(raw: dict[str, Any], by_no: dict[int, WaMessage]) -> list[WaMessage]:
    """The message an offer was read from when Gemini did not name it: the sender's message holding most of the quoted words (the latest
    of them). Without it the same land would be stored a second time on the next reading."""
    quoted = [q for q in (_norm(_clean(raw.get(k))) for k in ("extent_text", "price_text", "land_details", "road_width_text", "frontage_text")) if len(q) > 2]
    best: tuple[int, Any] = (0, None)

    def said(q: str, text: str) -> bool:
        words = set(q.split())  # typos are fixed in what Gemini writes, so most of the words is enough
        return bool(re.search(rf"(?<!\w){re.escape(q)}", text)) or len(words) > 2 and len(words & set(text.split())) >= 0.6 * len(words)

    for m in by_no.values():
        if m.direction == "in" and m.text:
            text = _norm(m.text)
            score = sum(1 for q in quoted if said(q, text))
            if score and score >= best[0]:
                best = (score, m)
    return [best[1]] if best[1] is not None else []


def normalize(raw: dict[str, Any], by_no: dict[int, WaMessage], settings: dict[str, Any],
              resolver: Callable[[str], tuple[Any, str, str]] = maplink.pin_for,
              known: Callable[[Any], set[str]] = lead_text.villages) -> dict[str, Any]:
    """One offer of Gemini's answer -> the lead's fields. The units, prices and shares are worked out here, and a number or a place that is
    not in the sender's messages is not taken over."""
    source = "\n".join(m.text for m in by_no.values() if m.direction == "in" and m.text)
    have = lead_text.numbers(source) | {v for v in (_num(raw.get(k)) for k in ("extent_value", "price_amount", "advance_amount", "landowner_share_pct")) if v is not None}
    ev_nos = [n for n in (raw.get("evidence") or []) if isinstance(n, int) and n in by_no]
    ev = [by_no[n] for n in ev_nos] or _trace(raw, by_no)
    out: dict[str, Any] = {"evidence_msgs": ev}

    # extent
    sq = F.extent_to_sqft(raw.get("extent_value"), raw.get("extent_unit"))
    stated = F.unit_text(raw.get("extent_value"), raw.get("extent_unit"))
    ext_text = F.tidy_extent(lead_text.typed(_clean(raw.get("extent_text")), have, stated)) or stated
    if sq is None and ext_text:
        sq = F.parse_extent(ext_text)
    out["land_extent"], out["extent_sqft"] = ext_text, sq

    # price / JV
    price_text = lead_text.typed(_clean(raw.get("price_text")), have, F.price_text(raw.get("price_amount"), raw.get("price_scale"), raw.get("price_basis")))
    deal = str(raw.get("deal_type") or "").upper()
    deal = deal if deal in ("OR", "JV") else ""
    ratio = F.parse_ratio(price_text)
    ask = F.ask_per_sqft(F.amount_to_inr(raw.get("price_amount"), raw.get("price_scale")), raw.get("price_basis"), sq)
    advance = F.amount_to_inr(raw.get("advance_amount"), raw.get("advance_scale"))
    if ask is None and price_text and deal != "JV":
        ask2, adv2 = F.parse_price(price_text, sq)
        ask, advance = ask2, advance or adv2
    elif advance is None and price_text:
        advance = F.parse_price(price_text, sq)[1]
    if not deal:
        deal = "JV" if ratio else ("OR" if ask else "")
    out["deal_type"], out["price_terms"], out["advance_inr"] = deal, price_text, advance
    out["ask_per_sqft"] = ask if deal != "JV" else None
    out["landowner_share_pct"] = F.landowner_share(ratio, str(settings.get("leads.jv_ratio_order", "ask")), raw.get("landowner_share_pct")) if deal == "JV" else None

    place, details = lead_text.right_places([_clean(raw.get("place")), _clean(raw.get("land_details"))], source, known)
    out["place"] = lead_text.stated_place(place, source)[:120]
    out["land_details"] = lead_text.typed_parts(details, have) or out["place"]
    out["road_width"] = lead_text.typed(_clean(raw.get("road_width_text")), have)
    out["frontage"] = lead_text.typed(_clean(raw.get("frontage_text")), have)
    out["confidence"] = _num(raw.get("confidence"))

    # pin: a WhatsApp map pin beats a link beats coordinates typed in the text
    out.update(lat=None, lon=None, pin_url="", pin_source="")
    pm = raw.get("pin_message")
    pin_msg = by_no.get(pm) if isinstance(pm, int) else None
    if pin_msg is None or pin_msg.lat is None:
        pin_msg = next((m for m in reversed(ev) if m.type == "location" and m.lat is not None), None)
    link = _clean(raw.get("map_link"))
    if pin_msg is not None and pin_msg.lat is not None and pin_msg.lon is not None:
        out.update(lat=round(pin_msg.lat, 6), lon=round(pin_msg.lon, 6), pin_source="whatsapp_pin", pin_url=link)
    else:
        # its own link first; then coordinates or links in the messages its facts come from
        text = " ".join([link] + [m.text for m in ev if m.text] + [out["land_details"]])
        pin, used, _why = resolver(text)
        if pin is not None:
            out.update(lat=pin.lat, lon=pin.lon, pin_source="link" if pin.source == "link" else "text", pin_url=used or link)
        else:
            out["pin_url"] = link or used
    out["map_link"], out["pin_options"] = link, []
    out["evidence_msgs"] = _with_sources(out, ev, by_no)
    return out


def _with_sources(out: dict[str, Any], ev: list[WaMessage], by_no: dict[int, WaMessage]) -> list[WaMessage]:
    """The messages of an offer, plus the one the size or the price stands in when Gemini forgot to name it. Only when it can be no other."""
    got = list(ev)
    for text in (out["land_extent"], out["price_terms"]):
        want = lead_text.numbers(text)
        if want and not want <= set().union(*(lead_text.numbers(m.text) for m in got if m.text)):
            where = [m for m in by_no.values() if m.direction == "in" and m.text and want <= lead_text.numbers(m.text)]
            if len(where) == 1:
                got.append(where[0])
    return got


# ------------------------------------------------------------------ matching and merging
def _norm(s: str) -> str:
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in (s or "")).split())


def _km(a: Lead, b: dict[str, Any]) -> float | None:
    if a.lat is None or a.lon is None or b.get("lat") is None or b.get("lon") is None:
        return None
    from .tnrera import haversine_km
    return haversine_km(a.lat, a.lon, b["lat"], b["lon"])


def _alike(L: Any, n: dict[str, Any]) -> float:
    a, b = _norm(L.land_details), _norm(n.get("land_details", ""))
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _same_size(L: Any, n: dict[str, Any], within: float = 0.02) -> bool:
    e1, e2 = L.extent_sqft, n.get("extent_sqft")
    return bool(e1 and e2) and abs(e1 - e2) / max(e1, e2) <= within


def _different(L: Any, n: dict[str, Any]) -> bool:
    """Clearly another land, even when both were read from the same message (one message often lists several lands)."""
    if _same_size(L, n) and _alike(L, n) >= 0.6:
        return False  # the same words and the same size: only its location was read differently this time
    d = _km(L, n)
    if d is not None:
        return d > 0.15
    e1, e2 = L.extent_sqft, n.get("extent_sqft")
    if not (e1 and e2) or abs(e1 - e2) / max(e1, e2) <= 0.02 or "extent_sqft" in (L.edited or []):
        return False
    a, b = _norm(L.land_details), _norm(n.get("land_details", ""))
    return "land_details" not in (L.edited or []) and bool(a and b) and SequenceMatcher(None, a, b).ratio() < 0.75


def find_match(leads: list[Any], n: dict[str, Any], ev_ids: list[str] | None = None, taken: set[str] | None = None) -> Any | None:
    """The stored lead this offer is about, if any. Messages already used by a lead are the strongest sign (it survives a
    person editing the lead's text); then the same pin; then the same wording or the same size and similar wording.
    `taken` = leads already matched in this reading: one reading lists every land once, so a second offer is never one of those."""
    leads = [L for L in leads if L.id not in (taken or ())]
    same = [L for L in leads if ev_ids and set(ev_ids) & set(L.evidence or []) and not _different(L, n)]
    if same:  # one message can list two lands of the same size: the one at the same location is meant
        return max(same, key=lambda L: (_same_size(L, n), (_km(L, n) or 0.0) <= 0.15, _alike(L, n)))
    for L in leads:
        d = _km(L, n)
        if d is not None:
            if d <= 0.15 and (_same_size(L, n, 0.5) or not (L.extent_sqft and n.get("extent_sqft"))):
                return L
            continue  # far apart, or the same spot but a land of quite another size: a different land
        if L.extent_sqft and n.get("extent_sqft") and "extent_sqft" not in (L.edited or []) and not _same_size(L, n, 0.1):
            continue  # brokers describe several lands on one road in the same words: 11 acres and 3.5 acres are two lands
        sim = _alike(L, n)
        if sim >= 0.75:
            return L
        nowhere = not (L.land_details and n.get("land_details")) and not (L.evidence and ev_ids)  # no place named, and one of them has no message
        if _same_size(L, n) and (sim >= 0.45 or nowhere) and (not L.deal_type or not n.get("deal_type") or L.deal_type == n["deal_type"]):
            return L
    return None


def once_each(offers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gemini sometimes lists one land twice in one answer: same message, words, size and price. Two different pins make two lands."""
    out: dict[tuple, dict[str, Any]] = {}
    for n in offers:
        key = (frozenset(m.id for m in n["evidence_msgs"]), n.get("extent_sqft"), _norm(n["land_details"]), _norm(n["price_terms"]))
        old = out.get(key)
        if old is not None and None not in (old["lat"], n["lat"]) and (old["lat"], old["lon"]) != (n["lat"], n["lon"]):
            key = (*key, n["lat"], n["lon"])
            old = out.get(key)
        if old is None or old["lat"] is None and n["lat"] is not None:
            out[key] = n
    return list(out.values())


def surest_first(leads: list[Any], offers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The offers of one reading in the order they should look for their lead: the one that fits a stored lead best goes first (its message,
    then its size, then its words), so another land from the same message cannot take that lead, and with it the analysis and the class."""
    def fit(n: dict[str, Any]) -> tuple:
        ids = {m.id for m in n.get("evidence_msgs") or []}
        return max(((_same_size(L, n), _alike(L, n)) for L in leads if ids & set(L.evidence or [])), default=(False, 0.0))
    return sorted(offers, key=fit, reverse=True)


def _apply(L: Lead, n: dict[str, Any]) -> None:
    locked = set(L.edited or [])
    for k in AUTO_FIELDS:
        v = n.get(k)
        if k in locked or v in (None, ""):
            continue
        setattr(L, k, v)


def _class_inputs(L: Lead) -> tuple:
    return (L.deal_type, L.ask_per_sqft, L.landowner_share_pct, L.road_width)


def upsert(db: Session, contact: str, n: dict[str, Any], settings: dict[str, Any], contact_row: WaContact | None,
           first_dir: str, total_msgs: int, taken: set[str] | None = None, shown: set[str] | None = None) -> tuple[Lead | None, bool]:
    """Store one offer. Returns (lead, created), or (None, False) when there is nothing to store: a lead you deleted that nobody has offered
    again since, the last few messages of a land stored long ago, or a land without a size and without a price. `shown` = the messages Gemini saw (only the latest of a long chat)."""
    ev: list[WaMessage] = n.pop("evidence_msgs", [])
    leads = db.query(Lead).filter_by(contact=contact).order_by(Lead.created_at).all()
    ev_ids = [m.id for m in ev]
    L = find_match(leads, n, ev_ids, taken)
    whole = lambda x: shown is None or set(x.evidence or []) <= shown  # noqa: E731
    if ev_ids and not (L is not None and whole(L)) and any(set(ev_ids) <= set(x.evidence or []) and not whole(x) for x in leads):
        return None, False  # nothing new, and its first message is too old to be shown: what is left would look like another, poorer offer
    created = L is None
    if created and not _has_terms(n):
        return None, False
    if created:
        gone = find_match(db.query(LeadDeleted).filter_by(contact=contact).all(), n, ev_ids)
        if gone is not None and not any(m.created_at > gone.deleted_at for m in ev):
            return None, False
    first = min((m.ts for m in ev), default=None)
    last = max((m.ts for m in ev), default=None)
    inputs0 = None if created else _class_inputs(L)
    if created:
        L = Lead(contact=contact, mobile=F.mobile_of(contact), mode="Outbound" if first_dir == "out" else "Inbound",
                 first_msg_at=first, last_msg_at=last)
        db.add(L)
    else:
        new_ids = [i for i in ev_ids if i not in (L.evidence or [])]
        if new_ids and first is not None and L.last_msg_at is not None:
            gap = timedelta(hours=float(settings.get("leads.repeat_gap_hours", 24)))
            if min(m.ts for m in ev if m.id in new_ids) - L.last_msg_at >= gap:
                L.offer_count = (L.offer_count or 1) + 1  # the same land sent again, later
        if last is not None and (L.last_msg_at is None or last > L.last_msg_at):
            L.last_msg_at = last
        if first is not None and (L.first_msg_at is None or first < L.first_msg_at):
            L.first_msg_at = first
    names = ((contact_row.book_name or contact_row.profile_name) if contact_row else "") or ""
    if not names:
        names = n.get("mediator_name", "")
    if "mediator_name" not in (L.edited or []) and not L.mediator_name:
        L.mediator_name = names or n.get("mediator_name", "")
    n.pop("mediator_name", None)
    _apply(L, n)
    if not {"lat", "pin_url"} & set(L.edited or []):
        L.pin_options = n.get("pin_options") or []
    if inputs0 is not None and _class_inputs(L) != inputs0 and L.class_by != "manual":
        L.classified_at = None  # what the class is based on changed (say a new price): the next pass works the class out again
    L.evidence = sorted(set((L.evidence or []) + ev_ids))
    L.msg_count = total_msgs
    if n.get("confidence") is not None:
        L.confidence = n["confidence"]
    L.extract_model = str(settings.get("gemini.model", ""))
    return L, created


# ------------------------------------------------------------------ the run
def _meaningful(n: dict[str, Any]) -> bool:
    """Skip an 'offer' with no land in it (Gemini sometimes lists a greeting)."""
    return bool(n.get("land_details") or n.get("land_extent") or n.get("pin_url") or n.get("lat") is not None or n.get("price_terms"))


def _has_terms(n: dict[str, Any]) -> bool:
    """The size or the price is known. Without both it is not an offer yet: no new lead is made from it. The chat is read again with the next
    message, so the land becomes a lead as soon as one of them is sent, with the location and details that came before."""
    price = n.get("ask_per_sqft") or n.get("landowner_share_pct") or n.get("advance_inr") or re.search(r"\d", n.get("price_terms") or "")
    return bool(n.get("extent_sqft") or re.search(r"\d", n.get("land_extent") or "") or price)


def pending_contacts(db: Session, quiet_s: float = 0) -> list[str]:
    """Senders with unread messages. With `quiet_s`, one who is still sending (a message in the last seconds) waits for the next pass, so
    lands forwarded together are read together; after five minutes the chat is read anyway."""
    rows = db.query(WaMessage.contact, func.min(WaMessage.created_at), func.max(WaMessage.created_at)).filter(WaMessage.extract_status == "pending").group_by(WaMessage.contact).all()
    t = now()
    return [c for c, first, last in rows if not quiet_s or (t - last).total_seconds() >= quiet_s or (t - first).total_seconds() >= 300]


def read_again() -> int:
    """Every chat is read once more by the background loop, after a change of the model or its instructions: the newest message of each counts
    as unread. Fields changed by hand and deleted leads stay as they are. Returns how many chats."""
    with session_scope() as db:
        newest = {c: i for i, c in db.query(WaMessage.id, WaMessage.contact).order_by(WaMessage.ts, WaMessage.created_at).all()}
        db.query(WaMessage).filter(WaMessage.id.in_(list(newest.values()))).update({"extract_status": "pending"}, synchronize_session=False)
    return len(newest)


def _label(row: WaContact | None, contact: str) -> str:
    """How a sender is named in the log: the saved name and the last 4 digits, never the whole number."""
    name = ((row.book_name or row.profile_name) if row else "") or ""
    return f"{name.strip()[:40]} (…{contact[-4:]})" if name.strip() else f"…{contact[-4:]}"


def _read_one(contact: str, resolver, ask) -> dict[str, Any]:
    """One sender, in three short steps so nothing is held open while Gemini or the network is slow:
    1) read the chat  2) ask Gemini and read maps links (no database open)  3) save the leads and mark the messages read."""
    with session_scope() as db:
        s = effective(db)
        text, by_no = transcript(db, contact, int(s["leads.context_messages"]))
        row = db.get(WaContact, contact)
        total = db.query(WaMessage).filter_by(contact=contact).count()
        first = db.query(WaMessage).filter_by(contact=contact).order_by(WaMessage.ts).first()
        pending_ids = [m.id for m in db.query(WaMessage).filter_by(contact=contact, extract_status="pending").all()]
        first_dir = first.direction if first else "in"
        has_text = any(m.type != "sticker" and (m.text or m.lat is not None) for m in by_no.values())
    label = _label(row, contact)
    offers: list[dict[str, Any]] = []
    sender: dict[str, Any] = {}
    if has_text:
        while time.time() < _PAUSE_UNTIL:
            time.sleep(1.0)
        data = ask(PROMPT + text, str(s["gemini.model"]))
        offers = [o for o in (data.get("offers") if isinstance(data, dict) else []) or [] if isinstance(o, dict)]
        sender = (data.get("sender") or {}) if isinstance(data, dict) and isinstance(data.get("sender"), dict) else {}
    ready: list[dict[str, Any]] = []
    for raw in offers:
        n = normalize(raw, by_no, s, resolver)  # may open a Maps link: no database is held here
        if not _meaningful(n):
            continue
        n["mediator_name"] = _clean(sender.get("name"))
        if sender.get("is_owner") is True:
            n["party_type"] = "Owner"
        ready.append(n)
    ready = once_each(ready)
    lead_places.settle(ready, by_no.values(), resolver)
    new = upd = bare = 0
    with session_scope() as db:
        taken: set[str] = set()
        for n in surest_first(db.query(Lead).filter_by(contact=contact).all(), ready):
            L, created = upsert(db, contact, n, s, row, first_dir, total, taken, {m.id for m in by_no.values()})
            if L is None:
                bare += 0 if _has_terms(n) else 1
                continue
            db.flush()
            taken.add(L.id)
            new, upd = new + (1 if created else 0), upd + (0 if created else 1)
        if pending_ids:
            db.query(WaMessage).filter(WaMessage.id.in_(pending_ids)).update({"extract_status": "done"}, synchronize_session=False)
    return {"label": label, "msgs": len(by_no), "new": new, "updated": upd, "bare": bare, "pins": sum(1 for n in ready if n.get("lat") is not None),
            "unpinned_links": sum(1 for n in ready if n.get("lat") is None and n.get("pin_url"))}


def run(limit_contacts: int | None = None, resolver: Callable[[str], tuple[Any, str, str]] = maplink.pin_for,
        ask: Callable[[str, str], Any] | None = None, force: bool = False, quiet_s: float = 0) -> dict[str, Any]:
    """Read every sender who has new messages (three at a time). Safe to call from the worker and from a button; one run at a time."""
    if not _lock.acquire(blocking=False):
        return {"busy": True}
    ask = ask or _ask
    stats = {"contacts": 0, "new": 0, "updated": 0, "empty": 0, "errors": 0}
    if not force and time.time() < _HALT_UNTIL:
        _lock.release()
        return {**stats, "halted": True}  # a run just stopped on repeated errors; the Read new messages button overrides this
    LAST.update(running=True, error="", total=0, done=0, current="", started_at=now().isoformat())
    try:
        if ask is _ask and not env().has_gemini:
            LAST["error"] = "GEMINI_API_KEY is not set"
            lead_log.log("read", "Cannot read messages: GEMINI_API_KEY is not set on the server", "error")
            return {**stats, "error": LAST["error"]}
        with session_scope() as db:
            todo = pending_contacts(db, quiet_s)
            s_ = effective(db)
        if limit_contacts:
            todo = todo[:limit_contacts]
        parallel = max(1, int(s_["leads.read_parallel"]))
        waiting = [c for c in todo if time.time() - _FAIL.get(c, 0) < RETRY_AFTER_S]  # failed a moment ago: try again later, not on every pass
        todo = [c for c in todo if c not in waiting]
        if not todo:
            if waiting:
                lead_log.log("read", f"{len(waiting)} sender(s) are waiting to be retried after an error", "warn")
            return stats
        LAST.update(total=len(todo))
        lead_log.log("read", f"Reading {len(todo)} sender(s) with new messages, {parallel} at a time" + (f" ({len(waiting)} more wait to be retried)" if waiting else ""))

        streak: list = ["", 0]  # the last error text and how many times in a row it happened
        stopped = threading.Event()

        def work(contact: str) -> None:
            global _PAUSE_UNTIL, _HALT_UNTIL
            if stopped.is_set():
                return  # the run was stopped on a repeated error: this sender simply stays unread for the next run
            try:
                r = _read_one(contact, resolver, ask)
            except Exception as e:  # noqa: BLE001 - one sender failing must not stop the others
                _FAIL[contact] = time.time()
                msg = lead_log.safe(e)
                why = plain.gemini(e) if isinstance(e, gemini.GeminiError) or "gemini" in msg.lower() else msg
                logging.getLogger("plotwise.leads").warning("reading …%s failed: %s", contact[-4:], msg)
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    with _prog:
                        fresh = time.time() >= _PAUSE_UNTIL
                        _PAUSE_UNTIL = time.time() + RATE_PAUSE_S
                    if fresh:
                        lead_log.log("read", f"Gemini says it is being asked too fast: pausing all reading for {RATE_PAUSE_S} seconds", "warn")
                with _prog:
                    stats["errors"] += 1
                    LAST["error"] = why
                    LAST["done"] += 1
                    streak[0], streak[1] = msg, (streak[1] + 1 if streak[0] == msg else 1)
                    stop_now = streak[1] >= SAME_ERROR_STOP and stats["contacts"] == 0 and not stopped.is_set()
                    if stop_now:
                        stopped.set()
                        _HALT_UNTIL = time.time() + HALT_S
                lead_log.log("read", f"…{contact[-4:]}: could not be read: {why}. Will retry in {RETRY_AFTER_S // 60} min", "error")
                if stop_now:
                    lead_log.log("read", f"Stopped after {SAME_ERROR_STOP} identical errors in a row and nothing read: {why}. Fix that, then press Read new messages "
                                         f"(it also retries by itself in {HALT_S // 60} minutes)", "error")
                return
            with _prog:
                streak[0], streak[1] = "", 0
                stats["contacts"] += 1
                stats["new"] += r["new"]
                stats["updated"] += r["updated"]
                stats["empty"] += 0 if (r["new"] or r["updated"]) else 1
                LAST["done"] += 1
                LAST["current"] = r["label"]
            left = f". {r['bare']} land(s) left out: no size and no price yet" if r["bare"] else ""
            if r["new"] or r["updated"]:
                bits = [f"{r['new']} new lead(s)" if r["new"] else "", f"{r['updated']} updated" if r["updated"] else ""]
                pin = f", {r['pins']} with a pin" if r["pins"] else (f", map link could not be opened yet (will retry)" if r["unpinned_links"] else "")
                lead_log.log("read", f"{r['label']}: {r['msgs']} messages -> " + ", ".join(b for b in bits if b) + pin + left, "ok")
            else:
                lead_log.log("read", f"{r['label']}: {r['msgs']} messages -> no land offer" + left, "info")

        with ThreadPoolExecutor(max_workers=parallel) as pool:
            for f in as_completed([pool.submit(work, c) for c in todo]):
                f.result()
        level = "warn" if stats["errors"] else "ok"
        lead_log.log("read", f"Finished: {stats['contacts']} read, {stats['new']} new and {stats['updated']} updated lead(s), "
                             f"{stats['empty']} without a land offer, {stats['errors']} error(s)", level)
        return stats
    finally:
        LAST.update(running=False, at=now().isoformat(), stats=stats, current="")
        _lock.release()
