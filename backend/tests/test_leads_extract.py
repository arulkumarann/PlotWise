"""WhatsApp messages -> leads. Gemini is replaced by a fake; every name, number and place here is made up."""
from datetime import datetime, timedelta

import pytest

from app.db import SessionLocal
from app.models import Lead, WaContact, WaMessage
from app.services import lead_extract as X
from app.services import lead_fields as F
from app.services import maplink

A = "919000000011"
B = "919000000012"
T0 = datetime(2026, 12, 1, 10, 0)


@pytest.fixture()
def db(client):
    X._FAIL.clear()
    X._PAUSE_UNTIL = 0.0
    with SessionLocal() as s:
        yield s


def msg(db, contact, n, text="", direction="in", type="text", lat=None, lon=None, hours=0, status="pending"):
    m = WaMessage(key=f"{contact}-{n}", contact=contact, direction=direction, ts=T0 + timedelta(hours=hours, minutes=n), type=type, text=text,
                  lat=lat, lon=lon, extract_status=status)
    db.add(m)
    db.commit()
    return m


def no_pin(_text):
    return None, "", ""


def fake(reply):
    calls = []

    def ask(prompt, model):
        calls.append(prompt)
        return reply(prompt) if callable(reply) else reply

    ask.calls = calls
    return ask


OR_OFFER = {"sender": {"name": "Test Kumar", "is_owner": False}, "offers": [{
    "evidence": [1, 2], "land_details": "Pallikaranai near test colony, 40 feet road", "extent_value": 1.25, "extent_unit": "acre",
    "extent_text": "1.25 Acres", "deal_type": "OR", "price_text": "Per ground 1.40 crores", "price_amount": 1.4, "price_scale": "crore",
    "price_basis": "per_ground", "road_width_text": "40 feet", "frontage_text": "175 feet", "map_link": None, "pin_message": 3, "confidence": 0.9}]}


def test_offer_becomes_a_lead_with_numbers_worked_out_in_code(db):
    db.add(WaContact(wa_id=A, profile_name="Kumar T", book_name="N S KUMAR TEST"))
    msg(db, A, 1, "Sir 1.25 acres Pallikaranai, per ground 1.40 crores", direction="in")
    msg(db, A, 2, "road 40 feet, frontage 175 feet")
    msg(db, A, 3, "", type="location", lat=12.9501, lon=80.2002)
    stats = X.run(ask=fake(OR_OFFER), resolver=no_pin)
    assert stats["new"] == 1 and stats["errors"] == 0
    L = db.query(Lead).one()
    assert L.contact == A and L.mobile == "9000000011"
    assert L.mediator_name == "N S KUMAR TEST"  # the name in Subham's phone book wins
    assert L.mode == "Inbound" and L.party_type == "Mediator" and L.deal_type == "OR"
    assert L.extent_sqft == 54450.0 and L.land_extent == "1.25 acres"
    assert L.ask_per_sqft == pytest.approx(1.4e7 / 2400, rel=1e-4)  # 1.40 crore per ground, never computed by the model
    assert (L.lat, L.lon, L.pin_source) == (12.9501, 80.2002, "whatsapp_pin")
    assert L.road_width == "40 feet" and L.frontage == "175 feet" and L.offer_count == 1
    assert all(m.extract_status == "done" for m in db.query(WaMessage).all())


def test_nothing_to_read_means_no_call_and_no_lead(db):
    assert X.run(ask=fake(OR_OFFER), resolver=no_pin)["contacts"] == 0
    msg(db, A, 1, "good morning sir", direction="in")
    ask = fake({"sender": {"name": None, "is_owner": None}, "offers": []})
    stats = X.run(ask=ask, resolver=no_pin)
    assert stats["empty"] == 1 and db.query(Lead).count() == 0
    assert db.query(WaMessage).one().extract_status == "done"
    assert X.run(ask=ask, resolver=no_pin)["contacts"] == 0 and len(ask.calls) == 1  # not read twice


def test_a_greeting_listed_as_an_offer_is_not_a_lead(db):
    msg(db, A, 1, "hello")
    X.run(ask=fake({"sender": {}, "offers": [{"evidence": [1], "land_details": None, "confidence": 0.2}]}), resolver=no_pin)
    assert db.query(Lead).count() == 0


def test_jv_share_uses_the_settings_rule_and_stays_unknown_when_unclear(db):
    msg(db, A, 1, "JV 60:40, 6 cr advance, 2 acres Test Nagar")
    offer = {"sender": {"name": "X", "is_owner": True}, "offers": [{"evidence": [1], "land_details": "Test Nagar", "extent_value": 2, "extent_unit": "acre",
             "deal_type": "JV", "price_text": "Ratio 60:40, 6 cr advance", "advance_amount": 6, "advance_scale": "crore"}]}
    X.run(ask=fake(offer), resolver=no_pin)
    L = db.query(Lead).one()
    assert L.deal_type == "JV" and L.party_type == "Owner" and L.ask_per_sqft is None
    assert L.landowner_share_pct is None  # 60:40 does not say whose 60 it is: a person decides
    assert L.advance_inr == 6e7
    assert F.landowner_share((50, 50), "ask") == 50
    assert F.landowner_share((60, 40), "first_is_landowner") == 60 and F.landowner_share((60, 40), "second_is_landowner") == 40
    assert F.landowner_share((60, 40), "ask", stated=55) == 55


def test_same_land_again_updates_one_lead_and_counts_a_repeat_only_after_a_gap(db):
    msg(db, A, 1, "1.25 acres Pallikaranai per ground 1.4 cr")
    offer = lambda ev: {"sender": {"name": "K"}, "offers": [{**OR_OFFER["offers"][0], "evidence": ev, "pin_message": None}]}
    X.run(ask=fake(offer([1])), resolver=no_pin)
    msg(db, A, 2, "price negotiable, road 40 ft", hours=2)  # same day: more details, not a repeat
    X.run(ask=fake(offer([1, 2])), resolver=no_pin)
    L = db.query(Lead).one()
    assert db.query(Lead).count() == 1 and L.offer_count == 1
    msg(db, A, 3, "sir still available, 1.25 acres Pallikaranai", hours=72)  # three days later: sent again
    X.run(ask=fake(offer([1, 2, 3])), resolver=no_pin)
    db.expire_all()
    L = db.query(Lead).one()
    assert db.query(Lead).count() == 1 and L.offer_count == 2
    assert len(L.evidence) == 3


def test_two_different_lands_from_one_sender_are_two_leads(db):
    msg(db, A, 1, "one"), msg(db, A, 2, "two")
    a = {**OR_OFFER["offers"][0], "evidence": [1], "pin_message": None, "land_details": "Pallikaranai near test colony"}
    b = {**OR_OFFER["offers"][0], "evidence": [2], "pin_message": None, "land_details": "Medavakkam main road property", "extent_value": 8, "extent_unit": "ground", "extent_text": "8 grounds"}
    X.run(ask=fake({"sender": {"name": "K"}, "offers": [a, b]}), resolver=no_pin)
    assert db.query(Lead).count() == 2


def test_a_person_edit_is_never_overwritten(db):
    msg(db, A, 1, "1.25 acres Pallikaranai per ground 1.4 cr, frontage 175 feet")
    X.run(ask=fake({"sender": {"name": "K"}, "offers": [{**OR_OFFER["offers"][0], "evidence": [1], "pin_message": None}]}), resolver=no_pin)
    L = db.query(Lead).one()
    L.road_width, L.land_details, L.edited = "my 60 ft", "typed by hand", ["road_width", "land_details"]
    db.commit()
    msg(db, A, 2, "road is 40 feet", hours=1)
    again = {**OR_OFFER["offers"][0], "evidence": [1, 2], "pin_message": None, "land_details": "Pallikaranai near test colony", "road_width_text": "40 feet"}
    X.run(ask=fake({"sender": {"name": "K"}, "offers": [again]}), resolver=no_pin)
    db.expire_all()
    L = db.query(Lead).one()
    assert db.query(Lead).count() == 1 and L.road_width == "my 60 ft" and L.land_details == "typed by hand"
    assert L.frontage == "175 feet"  # fields that were not edited keep updating


def test_pin_comes_from_a_link_when_there_is_no_whatsapp_pin(db):
    msg(db, A, 1, "location https://maps.app.goo.gl/test123 1.25 acres")
    seen = []

    def resolver(text):
        seen.append(text)
        return maplink.Pin(12.7, 80.2, "link", True), "https://maps.app.goo.gl/test123", ""

    offer = {**OR_OFFER["offers"][0], "evidence": [1], "pin_message": None, "map_link": "https://maps.app.goo.gl/test123"}
    X.run(ask=fake({"sender": {"name": "K"}, "offers": [offer]}), resolver=resolver)
    L = db.query(Lead).one()
    assert (L.lat, L.lon, L.pin_source) == (12.7, 80.2, "link") and L.pin_url == "https://maps.app.goo.gl/test123"
    assert seen and "maps.app.goo.gl/test123" in seen[0]


def test_one_sender_failing_does_not_stop_the_others_and_is_retried_later(db):
    msg(db, A, 1, "bad sender"), msg(db, B, 1, "good sender")

    def reply(prompt):
        if "bad sender" in prompt:
            raise RuntimeError("Gemini call failed: overloaded")
        return {"sender": {"name": "G"}, "offers": [{**OR_OFFER["offers"][0], "evidence": [1], "pin_message": None}]}

    stats = X.run(ask=fake(reply), resolver=no_pin)
    assert stats["errors"] == 1 and stats["new"] == 1
    assert db.query(WaMessage).filter_by(contact=A).one().extract_status == "pending"  # stays pending for the next try
    assert db.query(WaMessage).filter_by(contact=B).one().extract_status == "done"
    assert X.run(ask=fake(reply), resolver=no_pin)["contacts"] == 0  # backed off for a while: not hammered every tick
    X._FAIL.clear()
    assert X.run(ask=fake({"sender": {}, "offers": []}), resolver=no_pin)["contacts"] == 1


def test_without_a_gemini_key_it_says_so_instead_of_crashing(db):
    msg(db, A, 1, "1.25 acres")
    out = X.run()
    assert out["error"] == "GEMINI_API_KEY is not set"
    assert db.query(WaMessage).one().extract_status == "pending"


def test_transcript_labels_who_said_what_and_hides_nothing_important(db):
    msg(db, A, 1, "available", direction="in")
    msg(db, A, 2, "price?", direction="out")
    msg(db, A, 3, "", type="location", lat=12.9, lon=80.1)
    msg(db, A, 4, "", type="audio")
    text, by_no = X.transcript(db, A, 80)
    assert "#1" in text and "SENDER: available" in text and "SUBHAM: price?" in text
    assert "[map pin 12.900000, 80.100000]" in text and "[voice note, not read]" in text
    assert len(by_no) == 4


def test_read_again_keeps_what_a_person_typed_and_makes_no_second_lead(db):
    msg(db, A, 1, "Sir 1.25 acres Pallikaranai, per ground 1.40 crores")
    msg(db, A, 2, "road 40 feet, frontage 175 feet")
    msg(db, "919000000032", 1, "hello", status="done")
    ask = fake({**OR_OFFER, "offers": [{**OR_OFFER["offers"][0], "pin_message": None, "place": "Pallikaranai"}]})
    X.run(ask=ask, resolver=no_pin)
    db.query(Lead).update({"place": "Typed Place", "road_width": "", "edited": ["place"]})
    db.commit()
    assert X.read_again() == 2 and len(X.pending_contacts(db)) == 2
    X.run(ask=lambda p, m: ask(p, m) if "Pallikaranai" in p.rsplit("hello", 1)[0][-900:] else {"offers": []}, resolver=no_pin)
    db.expire_all()
    L = db.query(Lead).one()
    assert (L.place, L.road_width, L.offer_count) == ("Typed Place", "40 feet", 1) and X.pending_contacts(db) == []
