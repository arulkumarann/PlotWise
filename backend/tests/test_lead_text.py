"""What a lead is called, the checks on what Gemini rewrote, and one land sent by two people. Every name, number and place here is made up."""
from datetime import datetime, timedelta
import re
from types import SimpleNamespace

import pytest

from app.db import SessionLocal
from app.models import Analysis, GeoVillage, Lead, LeadLog, WaMessage
from app.services import lead_doubles, lead_ec, lead_extract as X, lead_fields as F, lead_text as T

A, B, C = "919000000051", "919000000052", "919000000053"
T0 = datetime(2026, 12, 20, 10, 0)


@pytest.fixture()
def db(client):
    X._FAIL.clear()
    X._PAUSE_UNTIL = 0.0
    with SessionLocal() as s:
        for i, v in enumerate(("Thaiyur", "Thiruporur", "Padappai", "Sriperumbudur", "Medavakkam")):
            s.add(GeoVillage(zone_id="1", zone="Chennai", district_id="1", district="Chengalpattu", sro_id="1", sro="Test", village_id=str(i), village=v, village_norm=v.lower()))
        s.commit()
        yield s


def say(db, contact, *texts, hours=0):
    n = db.query(WaMessage).filter_by(contact=contact).count()
    for i, t in enumerate(texts):
        db.add(WaMessage(key=f"{contact}-{n + i}", contact=contact, direction="in", ts=T0 + timedelta(hours=hours, minutes=n + i), type="text", text=t, extract_status="pending"))
    db.commit()


def read(db, *offers, name="Broker"):
    done = X.run(ask=lambda p, m: {"sender": {"name": name}, "offers": [dict(o) for o in offers]}, resolver=lambda _t: (None, "", ""))
    assert done["errors"] == 0, X.LAST["error"]
    db.expire_all()
    return db.query(Lead).order_by(Lead.created_at).all()


# ------------------------------------------------------------------ text
@pytest.mark.parametrize("raw,tidy,sqft", [
    ("44.acr", "44 acres", 44 * 43560), ("15grd", "15 grounds", 36000), ("11 ACER", "11 acres", 11 * 43560), ("1 acre", "1 acre", 43560), ("3.12.acres", "3.12 acres", 3.12 * 43560),
    ("3000 sq yard", "3000 sq yards", 27000), ("164000sft", "164000 sqft", 164000), ("1,64,000 sqft", "164000 sqft", None), ("2 acres 50 cents", "2 acres 50 cents", 2.5 * 43560),
    ("120 cents - 3 parts", "120 cents - 3 parts", 120 * 435.6), ("half acre", "half acre", None), ("", "", None)])
def test_a_size_is_tidied_but_never_changed(raw, tidy, sqft):
    assert F.tidy_extent(raw) == tidy
    if sqft:
        assert F.parse_extent(raw) == pytest.approx(sqft, abs=0.2) and F.parse_extent(tidy) == pytest.approx(sqft, abs=0.2)


def test_a_place_is_the_same_when_it_sounds_the_same():
    same = [("thiyour", "Thaiyur"), ("Sriperumputhur", "Sriperumbudur"), ("Padapei", "Padappai"), ("Sozhinganallur", "Sholinganallur"), ("Semmancheri", "Chemmancherry"), ("medavakam", "Medavakkam")]
    other = [("thiyour", "Thiruporur"), ("Mathur", "Mambakkam"), ("Tambaram", "Tharamani"), ("Padappai", "Padi")]
    assert all(T.same_name(a, b) for a, b in same) and not any(T.same_name(a, b) for a, b in other)


def test_title_is_the_area_without_numbers():
    t = lambda text="", **k: T.title(SimpleNamespace(**{**dict(place="", land_extent="", land_details=text, extent_sqft=None), **k}))  # noqa: E731
    assert t(place="Kattankulathur", land_extent="45 Acres", land_details="near the lake") == "Kattankulathur"
    assert t() == t(land_extent="44.acr") == t("8 grounds") == t("Total extant 33G") == "Area not given"
    said = {"3.5 km from Padappai Main road": "Padappai Main road", "1km from GST Road": "GST Road", "800m from Nazarathpet Metro Rail": "Nazarathpet Metro Rail", "Distance from Tambaram: 3.5 km": "Tambaram",
            "KARUNILAM (MINIMAM: 25 Acres)": "KARUNILAM", "Mathur 200'ft on road property": "Mathur on road property", "Location : Testur main road, near the school": "Testur main road",
            "Chennai (Nearby the Dental College": "Chennai Nearby the Dental College", "மயிலாப்பூர் மெயின் ரோட்டில்": "மயிலாப்பூர் மெயின் ரோட்டில்", "East Tambaram (near the lake)": "East Tambaram (near the lake)"}
    assert {k: t(k) for k in said} == said
    assert all(not re.search(r"\d", t(x)) for x in (*said, "Plot 12, 3rd street", "Vadapalani colony 1st st", "18 acres 600127 Testur 4 way Rd"))


def test_size_and_area_tell_two_lands_apart():
    t = lambda **k: T.with_size(SimpleNamespace(**{**dict(place="", land_extent="", land_details="", extent_sqft=None), **k}))  # noqa: E731
    assert t(place="Kattankulathur", land_extent="45 Acres", land_details="near the lake") == "45 acres, Kattankulathur"
    assert t(land_extent="44.acr") == "44 acres" and t(place="Padappai") == "Padappai" and t() == "Land without details"
    assert t(land_extent="1.25 acres", land_details="Location : Testur main road, near the school") == "1.25 acres, Testur main road"
    assert t(land_extent="4 acres", land_details="Dry land, Clear title, Padappai near Testur. 300 meters from the road") == "4 acres, Padappai near Testur"  # older leads have no place of their own
    assert t(land_extent="மொத்தம் 15 கிரவுண்ட் அதில் 2 கிரவுண்ட் ஓனர் வைத்துக் கொள்வார்", extent_sqft=36000, place="Madipakkam") == "15 grounds, Madipakkam"
    assert t(extent_sqft=54450, land_extent="") == "1.25 acres" and len(t(land_details="word " * 60)) < 70


# ------------------------------------------------------------------ what Gemini rewrote
OFFER = {"evidence": [1], "place": "Thaiyur", "land_details": "Thaiyur, 300 metres from OMR, dry land", "extent_value": 2, "extent_unit": "acre", "extent_text": "2 acres", "deal_type": "OR",
         "price_text": "4 crore per acre", "price_amount": 4, "price_scale": "crore", "price_basis": "per_acre", "road_width_text": "40 feet", "frontage_text": "120 feet", "confidence": 0.9}


def test_every_box_is_filled_in_clean_words_from_several_messages(db):
    say(db, A, "2 ACER dry land thiyour, 300 mtrs from omr", "per acer 4cr", "frontege 120 feets rode 40 feets")
    L, = read(db, {**OFFER, "evidence": [1, 2, 3]})
    assert (L.place, L.land_details, L.land_extent) == ("Thaiyur", "Thaiyur, 300 metres from OMR, dry land", "2 acres")
    assert (L.price_terms, L.road_width, L.frontage) == ("4 crore per acre", "40 feet", "120 feet") and L.ask_per_sqft == pytest.approx(4e7 / 43560, abs=0.01)
    assert len(L.evidence) == 3 and T.title(L) == "Thaiyur"


def test_the_message_with_the_size_is_found_when_gemini_forgets_to_name_it(db):
    say(db, A, "40.acr thaiyur", "4cr per acre", "2 acres padappai", "3 cr per acre")
    a, b = read(db, {**OFFER, "evidence": [2], "extent_value": 40, "extent_text": "40 acres", "land_details": "Thaiyur"},
                {**OFFER, "evidence": [3], "place": "Padappai", "land_details": "Padappai", "price_text": "3 crore per acre", "price_amount": 3})
    text = {m.id: m.text for m in db.query(WaMessage)}
    assert {text[i] for i in a.evidence} == {"40.acr thaiyur", "4cr per acre"} and {text[i] for i in b.evidence} == {"2 acres padappai", "3 cr per acre"}


def test_a_place_changed_into_another_place_is_put_back(db):
    say(db, A, "2 acres thiyour near omr road, 4cr per acre")
    L, = read(db, {**OFFER, "place": "Thiruporur", "land_details": "Thiruporur near OMR road"})
    assert L.place == "Thiyour" and L.land_details == "Thiyour near OMR road"


def test_a_place_nobody_named_is_not_taken_over_but_a_translation_is(db):
    say(db, A, "2 acres near omr road, 4cr per acre")
    L, = read(db, {**OFFER, "place": "Medavakkam", "land_details": "Near OMR road"})
    assert L.place == "" and L.land_details == "Near OMR road"
    say(db, B, "மேடவாக்கம் 2 ஏக்கர் 4 கோடி")
    M = read(db, {**OFFER, "place": "Medavakkam", "land_details": "Medavakkam"})[1]
    assert M.place == "Medavakkam" and T.title(M) == "Medavakkam"


def test_a_number_nobody_typed_is_not_taken_over(db):
    say(db, A, "2 acres thaiyur, 4cr per acre, one km from the lake")
    L, = read(db, {**OFFER, "land_details": "Thaiyur, 1 km from the lake, 300 metres from OMR", "extent_text": "20 acres", "price_text": "40 crore per acre", "road_width_text": "60 feet", "frontage_text": ""})
    assert L.land_details == "Thaiyur, 1 km from the lake" and L.land_extent == "2 acres" and L.price_terms == "4 crore per acre" and L.road_width == ""


# ------------------------------------------------------------------ no size and no price
BARE = {**OFFER, "extent_value": None, "extent_unit": None, "extent_text": None, "price_text": "price negotiable", "price_amount": None, "price_scale": None, "price_basis": None}


def test_no_lead_without_a_size_and_a_price_until_one_of_them_comes(db):
    say(db, A, "land in thaiyur, 300 mtrs from omr, road 40 feet 120 feet frontage, price negotiable")
    assert read(db, BARE) == []
    assert "1 land(s) left out: no size and no price yet" in db.query(LeadLog).filter(LeadLog.message.like("%no land offer%")).one().message
    say(db, A, "2 acres sir")
    L, = read(db, {**BARE, "evidence": [1, 2], "extent_value": 2, "extent_unit": "acre", "extent_text": "2 acres"})
    assert L.road_width == "40 feet" and T.title(L) == "Thaiyur"  # with what was said before


@pytest.mark.parametrize("has", [{"extent_value": 2, "extent_unit": "acre", "extent_text": "2 acres"}, {"price_text": "4 crore per acre", "price_amount": 4, "price_scale": "crore", "price_basis": "per_acre"},
                                 {"deal_type": "JV", "price_text": "JV 50:50"}])
def test_a_size_or_a_price_is_enough(db, has):
    say(db, A, "thaiyur 2 acres 4 cr per acre jv 50:50 300 omr")
    assert len(read(db, {**BARE, **has})) == 1


def test_more_details_without_a_price_still_reach_the_lead_they_belong_to(db):
    say(db, A, "2 acres thaiyur, 300 mtrs from omr, 4cr per acre")
    first, = read(db, {**OFFER, "road_width_text": None, "frontage_text": None})
    assert first.road_width == ""
    say(db, A, "thaiyur land 300 mtrs from omr, road is 40 feet")
    L, = read(db, {**BARE, "evidence": [1, 2], "frontage_text": None})
    assert L.id == first.id and L.road_width == "40 feet" and L.land_extent == "2 acres"


# ------------------------------------------------------------------ doubles
def lead(db, contact, **kw):
    L = Lead(**{**dict(contact=contact, mediator_name=f"Broker {contact[-1]}", mobile=contact[2:], deal_type="OR", land_extent="10 acres", extent_sqft=435600, land_details="Padappai, Orathur village"), **kw})
    db.add(L)
    db.commit()
    return L.id


def test_one_land_from_two_people_is_marked_on_both(db, client):
    a = lead(db, A, land_details="Padappai. Orathur Village.", ec_status="review")
    b = lead(db, B, land_details="Padapai, Orathur village, dry land")
    lead(db, A, land_details="Padappai. Orathur Village.", land_extent="9.99 acres", extent_sqft=435000)  # the same person again: not another person's
    lead(db, C, land_details="Medavakkam main road near the school")  # the same size somewhere else
    got = {r["id"]: r["doubles"] for r in client.get("/api/leads").json()}
    assert [(d["id"], d["from"], d["title"], d["analysed"]) for d in got[b]][0] == (a, "Broker 1", "Padappai", True) and [d["id"] for d in got[a]] == [b]
    assert sum(1 for v in got.values() if v) == 3  # both leads of the first sender, and the second sender's
    assert client.get(f"/api/leads/{a}").json()["lead"]["doubles"][0]["id"] == b
    sheet = client.get("/api/leads/preview").json()
    col = [c["key"] for c in sheet["columns"]].index("also_from")
    assert next(r["cells"][col] for r in sheet["rows"] if r["id"] == a) == "Broker 2"
    client.patch(f"/api/leads/{b}", json={"archived": True})
    assert client.get(f"/api/leads/{a}").json()["lead"]["doubles"] == []  # an archived lead is done with


def test_the_same_spot_is_one_land_unless_the_sizes_differ():
    mk = lambda c, lat, lon, sqft, text="Land": SimpleNamespace(id=f"{c}{lat}{sqft}", contact=c, lat=lat, lon=lon, extent_sqft=sqft, land_details=text, archived=False, created_at=T0)  # noqa: E731
    same = lead_doubles.same_land
    assert same(mk(A, 12.9, 80.1, 444000), mk(B, 12.9005, 80.1005, 435600)) and same(mk(A, 12.9, 80.1, None), mk(B, 12.9, 80.1, 435600))
    assert not same(mk(A, 12.9, 80.1, 435600), mk(B, 12.9, 80.1, 240000)) and not same(mk(A, 12.9, 80.1, 435600), mk(A, 12.9, 80.1, 435600))
    words = "Orathur village on the lake road"
    assert same(mk(A, 12.9, 80.1, 435600, words), mk(B, 12.905, 80.1, 435600, words)) and not same(mk(A, 12.9, 80.1, 435600, words), mk(B, 13.0, 80.1, 435600, words))  # 550 m and 11 km apart
    assert not same(mk(A, None, None, 435600, "Omr"), mk(B, None, None, 435600, "Omr"))  # a word or two says nothing
    # the quick search finds exactly the pairs that comparing every lead with every other one finds
    import random
    rnd = random.Random(7)
    many = [mk(rnd.choice((A, B, C)), round(12.9 + rnd.random() / 250, 5), round(80.1 + rnd.random() / 250, 5), rnd.choice((None, 435600, 444000, 500000)), rnd.choice((words, "Medavakkam main road"))) for _ in range(150)]
    for i, L in enumerate(many):
        L.id = str(i)
    want = {(a.id, b.id) for a in many for b in many if a is not b and same(a, b)}
    assert want and {(k, o.id) for k, v in lead_doubles.find(many).items() for o in v} == want


def test_analyses_named_after_the_broker_get_the_lands_name(db):
    db.add_all([Analysis(id="x1", name="Lead: Broker 1", status="review"), Analysis(id="x2", name="My own name", status="review")])
    lead(db, A, analysis_id="x1", place="Padappai")
    lead(db, B, analysis_id="x2", place="Padappai")
    assert lead_ec.name_by_land() == 1 and lead_ec.name_by_land() == 0
    db.expire_all()
    assert db.get(Analysis, "x1").name == "Lead: Padappai" and db.get(Analysis, "x2").name == "My own name"


def test_place_can_be_typed_and_then_stays(db, client):
    say(db, A, "2 acres thaiyur, 300 mtrs from omr, 4cr per acre")
    L, = read(db, {**OFFER, "road_width_text": None, "frontage_text": None})
    r = client.patch(f"/api/leads/{L.id}", json={"place": "  Thaiyur   East "}).json()["lead"]
    assert r["place"] == "Thaiyur East" and (r["title"], r["title_size"]) == ("Thaiyur East", "2 acres, Thaiyur East") and "place" in r["edited"]
    say(db, A, "still available")
    again, = read(db, {**OFFER, "road_width_text": None, "frontage_text": None})
    assert again.place == "Thaiyur East" and [x["id"] for x in client.get("/api/leads", params={"q": "yur east"}).json()] == [L.id]
