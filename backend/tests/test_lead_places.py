"""Several lands forwarded together: which location belongs to which. Every place, number and name is made up."""
from datetime import datetime, timedelta

import httpx
import pytest

from app.db import SessionLocal
from app.models import Lead, WaMessage, now
from app.services import lead_ec
from app.services import lead_extract as X
from app.services import maplink as M

A = "919000000021"
T0 = datetime(2026, 12, 28, 10, 32, 41)
LINK, LINK2 = "https://maps.app.goo.gl/fortyacres?g_st=aw", "https://maps.app.goo.gl/other"
SPOTS = {LINK: (12.96, 79.97), LINK2: (12.70, 80.05)}
SMALL = {"land_details": "Test Town B, dry land, single owner", "extent_value": 2.75, "extent_unit": "acre", "extent_text": "2.75acre", "deal_type": "OR", "price_text": "Per acre 3.5crs",
         "price_amount": 3.5, "price_scale": "crore", "price_basis": "per_acre", "confidence": 0.9}
BIG = {**SMALL, "land_details": "Test Town, DTCP approved for 29 acres", "extent_value": 40, "extent_text": "40acre", "price_text": "Per acre 4.60crs", "price_amount": 4.6}


@pytest.fixture()
def db(client):
    X._FAIL.clear()
    X._PAUSE_UNTIL = 0.0
    with SessionLocal() as s:
        yield s


def open_link(text):
    for u in M.find_links(text):
        if u in SPOTS:
            return M.Pin(*SPOTS[u], "link", True), u, ""
    return None, (M.find_links(text) or [""])[0], "The link opened but showed no exact location" if M.find_links(text) else ""


def chat(db, *lines):
    """(second, text) or (second, lat, lon), in the order they reached us."""
    for i, (s, *rest) in enumerate(lines):
        pin = len(rest) == 2
        db.add(WaMessage(key=f"m{i}", contact=A, direction="in", ts=T0 + timedelta(seconds=s), created_at=now() + timedelta(milliseconds=i), type="location" if pin else "text",
                         text="" if pin else rest[0], lat=rest[0] if pin else None, lon=rest[1] if pin else None, extract_status="pending"))
    db.commit()


def read(db, *offers):
    db.query(WaMessage).update({"extract_status": "pending"})
    db.commit()
    done = X.run(ask=lambda p, m: {"sender": {"name": "K"}, "offers": [dict(o) for o in offers]}, resolver=open_link)
    assert done["errors"] == 0, X.LAST["error"]  # a failed reading changes nothing, which could look like a pass
    db.expire_all()
    return {L.land_extent: L for L in db.query(Lead).order_by(Lead.created_at).all()}


FORWARDED = [(0, 12.98, 79.94), (0, "Test Town B 2.75acre. Per acre 3.5crs"), (1, LINK), (1, "Next"), (2, "Test Town. 40acre. Per acre 4.60crs")]  # the link came before "Next" by mistake


def test_two_lands_and_two_locations_sent_together_get_one_each(db):
    chat(db, *FORWARDED)
    got = read(db, {**SMALL, "evidence": [1, 2, 3], "pin_message": 1, "map_link": LINK}, {**BIG, "evidence": [5]})  # what Gemini made of it
    a, b = got["2.75 acres"], got["40 acres"]
    assert (a.lat, a.lon, a.pin_url, a.pin_source) == (12.98, 79.94, "", "whatsapp_pin")
    assert (b.lat, b.lon, b.pin_url, b.pin_source) == (12.96, 79.97, LINK, "link") and not a.pin_options and not b.pin_options


def test_reading_the_chat_again_never_makes_a_second_lead(db):
    chat(db, *FORWARDED)
    first = read(db, {**SMALL, "evidence": [2, 3], "pin_message": None, "map_link": LINK}, {**BIG, "evidence": [5]})
    ids = {L.id for L in first.values()}
    again = read(db, {**SMALL, "evidence": [1, 2, 3], "pin_message": 1, "map_link": LINK}, {**BIG, "evidence": [3, 5], "map_link": LINK})
    assert {L.id for L in again.values()} == ids and db.query(Lead).count() == 2
    assert again["2.75 acres"].lat == 12.98 and again["40 acres"].lat == 12.96


def test_an_older_wrong_location_is_corrected_not_doubled(db):
    chat(db, *FORWARDED)
    ids = [m.id for m in db.query(WaMessage).order_by(WaMessage.created_at)]
    db.add(Lead(id="old", contact=A, land_extent="2.75acre", extent_sqft=2.75 * 43560, land_details="Test Town B. Dry land. Single owner.", lat=12.96, lon=79.97, pin_url=LINK, evidence=ids[1:3]))
    db.commit()
    got = read(db, {**SMALL, "evidence": [1, 2, 3], "pin_message": 1, "map_link": LINK}, {**BIG, "evidence": [5]})
    assert db.query(Lead).count() == 2 and got["2.75 acres"].id == "old" and got["2.75 acres"].lat == 12.98 and got["40 acres"].lat == 12.96


def test_when_the_order_cannot_be_known_a_person_chooses(db, client):
    chat(db, (0, 12.98, 79.94), (0, LINK), (0, "Test Town B 2.75acre"), (0, "Test Town 40acre"))
    got = read(db, {**SMALL, "evidence": [1, 3], "pin_message": 1}, {**BIG, "evidence": [2, 4], "map_link": LINK})
    for L in got.values():
        assert L.lat is None and [(o["lat"], o["url"]) for o in L.pin_options] == [(12.98, ""), (12.96, LINK)]
    lead_ec.tick()
    d = client.get(f"/api/leads/{got['40 acres'].id}").json()["lead"]
    assert d["ec_status"] == "no_pin" and d["ec_note"] == "2 locations were sent together: choose the right one" and len(d["pin_options"]) == 2
    d = client.patch(f"/api/leads/{d['id']}", json={"lat": 12.96, "lon": 79.97, "pin_url": LINK}).json()["lead"]
    assert (d["lat"], d["pin_options"], d["ec_status"]) == (12.96, [], "queued")
    again = read(db, {**SMALL, "evidence": [1, 3], "pin_message": 1}, {**BIG, "evidence": [2, 4], "map_link": LINK})
    assert again["40 acres"].lat == 12.96 and not again["40 acres"].pin_options  # the choice stays


def test_one_land_with_two_locations_is_asked_and_three_lands_keep_what_is_clear(db):
    chat(db, (0, 12.98, 79.94), (1, LINK), (2, "Test Town B 2.75acre"))
    got = read(db, {**SMALL, "evidence": [1, 2, 3], "pin_message": 1, "map_link": LINK})
    assert got["2.75 acres"].lat is None and len(got["2.75 acres"].pin_options) == 2


def test_a_link_inside_the_lands_own_message_stays_with_it(db):
    chat(db, (0, f"Test Town B 2.75acre single owner dry land near the lake {LINK2}"), (1, 12.98, 79.94), (2, LINK), (3, "Test Town. 40acre."))
    got = read(db, {**SMALL, "evidence": [1], "map_link": LINK2}, {**BIG, "evidence": [2, 4], "pin_message": 2})
    assert got["2.75 acres"].pin_url == LINK2 and got["2.75 acres"].lat == 12.70


def test_a_pin_and_a_link_to_the_same_spot_are_one_location(db):
    chat(db, (0, 12.9601, 79.9701), (1, LINK), (2, "Test Town. 40acre."))
    L = read(db, {**BIG, "evidence": [1, 2, 3], "pin_message": 1, "map_link": LINK})["40 acres"]
    assert (L.lat, L.pin_url) == (12.9601, LINK) and not L.pin_options


def test_a_link_that_cannot_be_read_yet_goes_to_the_right_land_and_is_retried(db):
    dead = "https://maps.app.goo.gl/noanswer"
    chat(db, (0, 12.98, 79.94), (0, "Test Town B 2.75acre"), (1, dead), (2, "Test Town. 40acre."))
    got = read(db, {**SMALL, "evidence": [1, 2, 3], "pin_message": 1, "map_link": dead}, {**BIG, "evidence": [4]})
    assert got["40 acres"].pin_url == dead and got["40 acres"].lat is None and got["2.75 acres"].pin_url == ""


def test_the_same_spot_with_another_size_is_another_land(db):
    chat(db, (0, "Test Town. 40acre."))
    db.add(Lead(id="small", contact=A, land_extent="2.75acre", extent_sqft=2.75 * 43560, land_details="Something else", lat=12.96, lon=79.97))
    db.commit()
    read(db, {**BIG, "evidence": [1], "map_link": LINK})
    assert db.query(Lead).count() == 2 and db.get(Lead, "small").land_extent == "2.75acre"


def test_a_sender_who_is_still_sending_is_read_on_the_next_pass(db):
    chat(db, (0, "Test Town. 40acre."))
    assert X.pending_contacts(db, quiet_s=20) == [] and X.pending_contacts(db) == [A]
    db.query(WaMessage).update({"created_at": now() - timedelta(seconds=25)})
    db.commit()
    assert X.pending_contacts(db, quiet_s=20) == [A]
    db.query(WaMessage).update({"created_at": now() - timedelta(minutes=6)})
    db.add(WaMessage(key="late", contact=A, direction="in", ts=T0, type="text", text="one more", extract_status="pending"))
    db.commit()
    assert X.pending_contacts(db, quiet_s=20) == [A]  # not put off for ever


def test_a_moved_pin_is_shown_next_to_an_older_analysis(db, client):
    from app.models import Analysis
    db.add(Analysis(id="a1", name="Lead", status="review", subject_lat=12.96, subject_lon=79.97))
    db.add(Lead(id="l1", contact=A, lat=12.98, lon=79.94, analysis_id="a1", ec_status="review"))
    db.commit()
    assert client.get("/api/leads/l1").json()["lead"]["pin_moved"] is True


# ------------------------------------------------------------------ several lands described in the same words
ROAD = {**SMALL, "land_details": "Test road to Sample town on main road, dry land, suitable for layouts", "map_link": None}


def test_two_sizes_on_one_road_are_two_lands_even_when_the_words_are_the_same(db):
    chat(db, (0, "Test road to Sample town 11 acres"), (9000, "Test road to Sample town 3.5 acres"))
    got = read(db, {**ROAD, "extent_value": 11, "extent_text": "11 acres", "evidence": [1]}, {**ROAD, "extent_value": 3.5, "extent_text": "3.5 acres", "evidence": [2]})
    assert set(got) == {"11 acres", "3.5 acres"} and [L.offer_count for L in got.values()] == [1, 1]


@pytest.mark.parametrize("turned", [False, True])
def test_a_lead_never_becomes_another_land_from_the_same_message(db, turned):
    """An older reading had put both messages on the 11 acre lead: it stays the 11 acre lead, with its analysis, and the other becomes a new one."""
    chat(db, (0, "Test road to Sample town 11 acres"), (9000, "Test road to Sample town 3.5 acres"))
    ids = [m.id for m in db.query(WaMessage).order_by(WaMessage.ts)]
    db.add(Lead(id="old", contact=A, land_extent="11 acres", extent_sqft=11 * 43560, land_details=ROAD["land_details"], evidence=ids, analysis_id="a1", lead_class="good"))
    db.commit()
    offers = [{**ROAD, "extent_value": 3.5, "extent_text": "3.5 acres", "evidence": [2]}, {**ROAD, "extent_value": 11, "extent_text": "11 acres", "evidence": [1]}]
    got = read(db, *(offers[::-1] if turned else offers))
    assert got["11 acres"].id == "old" and got["11 acres"].analysis_id == "a1" and db.query(Lead).count() == 2 and not got["3.5 acres"].analysis_id


@pytest.mark.parametrize("turned", [False, True])
def test_two_lands_of_almost_the_same_size_keep_their_own_lead(db, turned):
    chat(db, (0, "Lake road 3.12 acres. Test radial road 3.15 acres"))
    m = db.query(WaMessage).one().id
    lake, radial = {**ROAD, "land_details": "Lake road to the beach", "extent_value": 3.12, "extent_text": "3.12 acres", "evidence": [1]}, {**ROAD, "land_details": "Radial property, approved", "extent_value": 3.15, "extent_text": "3.15 acres", "evidence": [1]}
    db.add(Lead(id="lake", contact=A, land_extent="3.12 acres", extent_sqft=3.12 * 43560, land_details="Lake road to the beach", evidence=[m]))
    db.commit()
    got = read(db, *((lake, radial) if turned else (radial, lake)))
    assert got["3.12 acres"].id == "lake" and db.query(Lead).count() == 2


def test_the_same_land_sent_again_with_a_rounded_size_stays_one_lead(db):
    chat(db, (0, "Test road to Sample town 11 acres"))
    read(db, {**ROAD, "extent_value": 11, "extent_text": "11 acres", "evidence": [1]})
    db.add(WaMessage(key="again", contact=A, direction="in", ts=T0 + timedelta(days=4), type="text", text="Test road to Sample town 10.8 acres", extract_status="pending"))
    db.commit()
    read(db, {**ROAD, "extent_value": 10.8, "extent_text": "10.8 acres", "evidence": [2]})
    assert db.query(Lead).one().offer_count == 2


def test_an_offer_without_its_message_number_is_not_stored_twice(db):
    chat(db, (0, "18 GROUND test colony"), (4000, "8 GROUND"), (9000, "300 acre\n9cr per ground"), (9900, "100 / 300 acres available"))
    bare = {**SMALL, "land_details": "", "price_amount": None, "price_text": ""}
    a, b = {**bare, "extent_value": 8, "extent_unit": "ground", "extent_text": "8 GROUND"}, {**bare, "extent_value": 300, "extent_text": "300 acre", "price_text": "9cr per ground"}
    first = read(db, {**a, "evidence": [2]}, {**b, "evidence": [3]})
    again = read(db, {**a, "evidence": []}, {**b, "evidence": []})  # Gemini forgot which messages
    assert db.query(Lead).count() == 2 and {L.id for L in again.values()} == {L.id for L in first.values()}
    assert [len(L.evidence) for L in again.values()] == [1, 1]  # traced to the same messages: not to '18 GROUND' or '300 acres available'


def test_the_last_messages_of_an_old_land_do_not_make_a_new_one(db):
    """A long chat is read from its latest messages only: the offer itself is no longer among them, its map link and a later remark are."""
    from app.models import AppSetting
    chat(db, (0, "Test Hill 45 acres. Per acre 5cr"), (3000, LINK), (9000, "Total area up to 40 acres"), (9500, "Test Town B 2.75acre"))
    old = {**BIG, "land_details": "Test Hill near the lake", "extent_value": 45, "extent_text": "45 acres"}
    first = read(db, {**old, "evidence": [1, 2, 3], "map_link": LINK}, {**SMALL, "evidence": [4]})
    db.add(AppSetting(key="leads.context_messages", value=3))
    db.commit()
    rest = {**BIG, "land_details": "Another name", "extent_value": 40, "extent_text": "Total 40 acres", "price_text": "", "price_amount": None}
    again = read(db, {**rest, "evidence": [1, 2], "map_link": LINK}, {**SMALL, "evidence": [3]})
    assert set(again) == {"45 acres", "2.75 acres"} and again["45 acres"].id == first["45 acres"].id
    assert again["45 acres"].land_details == "Test Hill near the lake" and again["45 acres"].ask_per_sqft == first["45 acres"].ask_per_sqft
    db.add(WaMessage(key="new", contact=A, direction="in", ts=T0 + timedelta(seconds=9900), type="text", text="Test Hill: price now 4cr per acre", extract_status="pending"))
    db.commit()
    now_4 = read(db, {**old, "price_text": "4cr per acre", "price_amount": 4, "evidence": [1, 3]}, {**SMALL, "evidence": [2]})
    assert now_4["45 acres"].price_terms == "4cr per acre" and db.query(Lead).count() == 2  # a new message still updates it


def test_one_land_listed_twice_in_one_answer_is_one_lead(db):
    chat(db, (0, "Sample property sketch"), (5000, "3 plots of 5 acres each, two places"))
    bare = {**SMALL, "land_details": "Sample property sketch", "extent_value": None, "extent_text": "", "price_amount": None, "price_text": "", "evidence": [1]}
    five = {**SMALL, "land_details": "5 acres", "extent_value": 5, "extent_text": "5 acres", "evidence": [2]}
    read(db, bare, dict(bare), {**five, "map_link": LINK}, {**five, "map_link": LINK2}, {**five, "map_link": LINK2})
    assert sorted((L.land_extent, L.lat) for L in db.query(Lead) if L.lat) == [("5 acres", 12.70), ("5 acres", 12.96)] and db.query(Lead).count() == 2  # the sketch has no size and no price


# ------------------------------------------------------------------ Maps links that show no exact spot
def page(url_after, body):
    def h(req):
        return httpx.Response(302, headers={"location": url_after}) if req.url.host == "maps.app.goo.gl" else httpx.Response(200, text=body)
    return httpx.Client(transport=httpx.MockTransport(h))


NAMED = "https://www.google.com/maps/place/Some+Site,+Test+Nagar/data=!4m2!3m1!1s0x3a52000000000001:0x9700000000000001"


def test_googles_starting_view_is_never_taken_for_the_place():
    c = page(NAMED, '<meta content="https://maps.google.com/maps/api/staticmap?center=13.080986%2C80.20951&zoom=12"> /@13.080986,80.20951,12z')
    assert M.resolve("https://maps.app.goo.gl/abc", c) == (None, "The link opened but showed no exact location")


def test_a_named_place_is_opened_in_a_browser(monkeypatch):
    client = page(NAMED, "<html>")
    monkeypatch.setattr(M.httpx, "Client", lambda **k: client)
    asked = []
    monkeypatch.setattr(M, "in_browser", lambda u: asked.append(u) or M.Pin(12.8, 80.04, "link", True))
    assert M.resolve("https://maps.app.goo.gl/abc")[0].lat == 12.8 and asked == [NAMED]


def test_directions_lead_to_the_land_not_to_where_the_sender_stood():
    assert M.coords_in("https://www.google.com/maps/dir/13.0100001,79.600001/12.432101,80.123401/data=!4m8!3e0").lat == 12.432101
    assert M.coords_in("https://www.google.com/maps/dir//12.4321,+80.1234/@13.1,79.7,9z").lon == 80.1234
    assert M.coords_in("https://www.google.com/maps/dir/13.0100001,79.600001/Some+Site/@12.8,79.9,9z") is None


def test_only_google_addresses_are_opened_in_the_browser(monkeypatch):
    monkeypatch.setattr("app.services.browser.browser_session", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not open")))
    assert M.in_browser("https://evil.example/maps") is None
