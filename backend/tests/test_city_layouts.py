"""Inside a city the town survey number (T.S. No.) is the survey number: only that is searched, with the part after the slash. Also: plain
numbers that are surveys of their own, and the warnings about a layout's details before anyone types a CAPTCHA."""
from datetime import date

import pytest

from app.db import SessionLocal
from app.models import Analysis, ECTask, GeoVillage, Layout, ReraProject
from app.services import pipeline as P
from app.services import plan_check
from app.services import tnrera as T
from app.services.analytics import on_own_land, own_land
from app.services.geo import norm_place
from app.settings_schema import DEFAULTS

CITY = ("Project Name: Test Avenue Registration for layout of house sites with 9 Plots comprised in Old S.No.56/2pt, 57/2pt & 60pt, T.S.No.91/3 & 91/4, "
        "Block No.32, Ward - 01 of Villivakkam Village, Aminjikarai Taluk, Chennai District.")


@pytest.mark.parametrize("text,town,other", [
    (CITY, ["91/3", "91/4"], ["56/2", "57/2", "60"]),
    ("comprised in T.S.Nos.28/2 (Old S.No.95/1 Part), 29/1 (Old S.No.82/3B), 29/2 Part (Old S.No.83/2B), Block No.21 of A Village", ["28/2", "29/1", "29/2"], ["95/1", "82/3B", "83/2B"]),
    ("comprised in S.No.476/1(pt), T.S.No: 30, 31, 32, Ward-D, Block 23, B Village", ["30", "31", "32"], ["476/1"]),
    ("comprised in S.Nos.156/1, 2, 2Bpt, 4th Cross Street, comprised in T.S.No.21, Ward No.001", ["21"], ["156/1", "156/2", "156/2B"]),
    ("Town Survey Ward - N, Block -01, TS.No.1/6 S.F.No.2/1E5A of C Village", ["1/6"], ["2/1E5A"]),
    ("comprised in T.S.Nos.5/2A1, 2A2, 5/3A of D Village", ["5/2A1", "5/2A2", "5/3A"], []),
    ("comprised in Old S.No.169/1B1PT, 170/2BPT, 2APT, T.S.No.15/3, Block No.15", ["15/3"], ["169/1B1", "170/2B", "170/2A"]),
    ("comprised in T.S.No : 12/1, 12/2 12/3, 12/4A & 14/2 - WARDB, BLOCK:13 of E village", ["12/1", "12/2", "12/3", "12/4A", "14/2"], []),
    ("comprised in T.S.No.715A/1, 717A, 750, Ward No: 04", ["715A/1", "717A", "750"], []),
    ("comprised in Old T.S.No.5/1, New T.S.No.8/2, Block 3", ["8/2"], []),
    ("comprised in Survey Nos.12/3, 14 of F Village", [], []),
    ("24 PLOTS 5 to 9 comprised in S.No.12/3 of G Village", [], []),
])
def test_town_survey_numbers_are_read_apart_from_the_old_ones(text, town, other):
    assert T.town_surveys(text) == (town, other)


@pytest.mark.parametrize("tokens,full", [
    (["57/2pt", "60pt"], ["57/2", "60"]), (["56/1", "56/2", "57", "58/3", "90"], ["56/1", "56/2", "57", "58/3", "90"]),
    (["996/1A", "2", "1007"], ["996/1A", "996/2", "1007"]), (["2/3", "4"], ["2/3", "2/4"]), (["13/12", "13", "14", "15"], ["13/12", "13/13", "13/14", "13/15"]),
    (["1/2", "2", "3"], ["1/2", "2", "3"]),  # 1/2 is already there, so the 2 is another survey
    (["176A/1A1", "1B2", "178/2B"], ["176A/1A1", "176A/1B2", "178/2B"]), (["9/part", "117/part"], ["9", "117"]),
    (["15/3", "BlockNo.15", "WardNo.J", "4thCrossStreet"], ["15/3"]), (["(AsperPattaOldS.No.598/1B1APT"], ["598/1B1A"]),
    (["18(OldS.Nos.157/5C", "157/5E"], ["18", "157/5E"]),
])
def test_every_number_of_a_list_in_full(tokens, full):
    assert T.full_numbers(tokens)[0] == full and own_land(tokens) == full


def test_numbers_that_can_be_read_in_two_ways_are_named():
    assert T.unsure_town_numbers("T.S.Nos.4/23, 5/2 and 6/2, 10, 11, Ward-4") == ["10"]
    assert T.unsure_town_numbers("T.S.Nos.69/1, 70/1, 72, 73") == [] and T.unsure_town_numbers("S.No. 6/2, 10") == []


def test_a_survey_number_marked_pt_is_not_left_out():
    assert T.base_surveys(["56/2pt", "57/2pt", "60pt"]) == ["56", "57", "60"]
    assert T.base_surveys(["82/1", "82/2", "83", "92/1", "97/3", "98", "99/1B"]) == ["82", "83", "92", "97", "98", "99"]
    assert on_own_land("S.No 60/1", own_land(["57/2pt", "60pt"])) and not on_own_land("S.No 61/1", own_land(["57/2pt", "60pt"]))


def test_a_city_layout_is_searched_by_its_town_number_only():
    surveys, village, taluk, district = T._parse_place(CITY)
    assert surveys == ["T.S. 91/3", "T.S. 91/4", "56/2", "57/2", "60"] and (village, taluk, district) == ("Villivakkam", "Aminjikarai", "Chennai")
    assert T.search_surveys(surveys) == ["91/3", "91/4"] and T.search_surveys(["56/2", "60"]) == ["56", "60"] and T.search_surveys([]) == []
    assert T.search_surveys(["TS No.91/3", "56/2"]) == ["91/3"]  # however a person types it
    assert P._item("V", "91/3") == {"village": "V", "survey": "91", "sub": "3"} and P._item("V", "T.S. 30") == {"village": "V", "survey": "30", "sub": ""}


@pytest.mark.parametrize("text,village", [
    ("comprised in T.S.No.1/6, Ward - D, Block No. 2 of Tambaram Village, Tambaram Taluk, Chengalpattu District.", "Tambaram"),
    ("comprised in Old Survey No. 513/1 of T.S No. 52/1, 95 of Block No. 4 of Pungathur Village, Tiruvallur Taluk, Tiruvallur District.", "Pungathur"),
    ("Comprised in T.S.No. 20/3 , Ward - C , Block No. 16 of 48.Kailasampalayam Village , Thiruchengode Taluk , Namakkal District.", "Kailasampalayam"),
    ("comprised in T.S.No.49, Ward-B, Block-5 of Vandavasi Municipality, Vandavasi Taluk, Tiruvannamalai District.", "Vandavasi"),
    ("comprised in Town Survey No. 4/2 of Ward – A, Block No. 2, Namakkal Taluk, Namakkal District.", ""),
])
def test_the_village_is_not_the_ward_or_the_block(text, village):
    assert T._parse_place(text)[1] == village


# ------------------------------------------------------------------ with the database
def village(db, name, sro="Villivakkam", district="Chennai North", zone="Chennai"):
    db.add(GeoVillage(zone_id="1", zone=zone, district_id="1", district=district, sro_id="1", sro=sro, village_id="1", village=name, village_norm=norm_place(name)))


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        village(s, "Villivakkam")
        village(s, "Mannur", "Sriperumbudur", "Kancheepuram", "Kancheepuram")
        s.add(Analysis(id="a1", name="x"))
        s.add(ReraProject(reg_no="TN/29/Layout/1/2025", reg_date=date(2025, 7, 1), year=2025, project_name="Test Avenue", name_norm="test avenue", plots=9, village="D",
                          taluk="Aminjikarai", district="Chennai", survey_numbers=["56/2pt", "57/2pt", "60pt", "91/3", "91/4", "BlockNo.32"], description=CITY))
        s.commit()
        yield s


def prepare(db, lay):
    db.add(lay)
    db.commit()
    P._stage_plan("a1", [lay.id], {**DEFAULTS, "sources.gemini": False}, __import__("threading").Event())
    db.expire_all()
    return db.get(Layout, lay.id)


def test_registrations_saved_earlier_are_read_again_once(db):
    assert T.refresh_town_rows(db) == 1
    db.commit()
    p = db.get(ReraProject, "TN/29/Layout/1/2025")
    assert p.survey_numbers[:2] == ["T.S. 91/3", "T.S. 91/4"] and p.village == "Villivakkam" and T.refresh_town_rows(db) == 0
    assert T.display_name(ReraProject(reg_no="x", project_name="", survey_numbers=p.survey_numbers, village=p.village)) == "Layout at T.S. No. 91/3, Villivakkam"


def test_a_description_that_was_cut_short_is_left_alone(db):
    p = db.get(ReraProject, "TN/29/Layout/1/2025")
    p.description = (CITY + " x" * 800)[:1200]
    db.commit()
    assert T.refresh_town_rows(db) == 0 and p.survey_numbers[0] == "56/2pt"


def test_a_layout_made_earlier_gets_the_town_number_and_is_searched_by_it(db):
    T.refresh_town_rows(db)
    lay = prepare(db, Layout(id="l1", analysis_id="a1", project_name="Test Avenue", rera_no="TN/29/Layout/1/2025", village="D", taluk="Aminjikarai", district="Chennai",
                             survey_numbers=["56/2pt", "57/2pt", "60pt", "91/3", "91/4", "BlockNo.32"], provenance={"survey_numbers": {"source": "user"}}))
    assert lay.plan[0]["villages"] == [{"village": "Villivakkam", "surveys": ["91/3", "91/4"]}] and lay.village == "Villivakkam"
    assert plan_check.problems(db, lay) == []
    P.build_tasks("a1", {**DEFAULTS})
    db.expire_all()
    assert [t.items for t in db.query(ECTask).all()] == [[{"village": "Villivakkam", "survey": "91", "sub": "3"}, {"village": "Villivakkam", "survey": "91", "sub": "4"}]]


def test_numbers_a_person_typed_are_kept(db):
    T.refresh_town_rows(db)
    lay = prepare(db, Layout(id="l1", analysis_id="a1", project_name="Test Avenue", rera_no="TN/29/Layout/1/2025", village="Villivakkam", survey_numbers=["77/1", "91/3"]))
    assert lay.survey_numbers == ["77/1", "91/3"] and lay.plan[0]["villages"][0]["surveys"] == ["77", "91"]


def test_an_older_search_of_the_whole_survey_is_not_taken_for_the_part(db):
    lay = prepare(db, Layout(id="l1", analysis_id="a1", project_name="Test Avenue", village="Villivakkam", survey_numbers=["91"]))
    P.build_tasks("a1", {**DEFAULTS})
    db.expire_all()
    t = db.query(ECTask).one()
    t.status, t.searched_at = "done", P.now()
    lay.survey_numbers = ["T.S. 91/3"]
    db.commit()
    P._stage_plan("a1", ["l1"], {**DEFAULTS, "sources.gemini": False}, __import__("threading").Event())
    ids = P.build_tasks("a1", {**DEFAULTS})
    db.expire_all()
    left = db.query(ECTask).one()
    assert ids == [left.id] and left.status == "pending" and left.items[0]["sub"] == "3"


# ------------------------------------------------------------------ warnings before a run
def problems(db, **kw):
    plan = kw.pop("plan", None)
    lay = Layout(id="l9", analysis_id="a1", project_name="P", **kw)
    if plan is None:
        lay = prepare(db, lay)
    else:
        lay.plan = plan
        db.add(lay)
        db.commit()
    return plan_check.problems(db, lay)


def test_a_good_layout_has_no_warning(db):
    assert problems(db, village="Mannur", taluk="Sriperumbudur", district="Kancheepuram", survey_numbers=["12/2"]) == []


def test_a_village_the_portal_does_not_know_stops_the_search(db):
    p = problems(db, village="New Survey No. 64", district="Chennai", survey_numbers=["64"])
    assert [x["level"] for x in p] == ["stop"] and "New Survey No. 64" in p[0]["text"]


def test_no_village_and_no_survey_number(db):
    assert "names no village" in problems(db, village="", survey_numbers=["64"])[0]["text"]


def test_no_survey_number(db):
    p = problems(db, village="Mannur", district="Kancheepuram", survey_numbers=[])
    assert p == [{"level": "stop", "text": "No survey number for Mannur. Add it"}]


def test_a_village_that_only_looks_alike_is_to_be_checked(db):
    p = problems(db, village="Mannurpet", taluk="Ambattur", district="Chennai", survey_numbers=["12/2"])
    assert [x["level"] for x in p] == ["check"] and "Mannurpet" in p[0]["text"] and "Sriperumbudur" in p[0]["text"]


def test_a_plan_typed_by_hand_is_only_checked_for_what_cannot_work(db):
    hand = {"plan": {"source": "user"}}
    office = {"zone": "Kancheepuram", "district": "Kancheepuram", "sro": "Sriperumbudur"}
    ok = [{**office, "villages": [{"village": "Mannur", "surveys": ["12"]}]}]
    assert problems(db, village="Elsewhere", survey_numbers=["99/1"], provenance=hand, plan=ok) == []
    db.query(Layout).delete()
    bad = [{**office, "villages": [{"village": "Villivakkam", "surveys": ["abc"]}]}]
    texts = " | ".join(x["text"] for x in problems(db, village="x", survey_numbers=["T.S. 91/3"], provenance=hand, plan=bad))
    assert "“abc” is not a survey number" in texts and "not in the list of the Sriperumbudur office" in texts and "T.S. No. is 91/3" in texts


def test_two_villages_in_one_registration_are_pointed_out(db):
    db.add(ReraProject(reg_no="R2", project_name="Two", description="comprised in S.No.41/1 part, 47/2 of Mannur Village and S.Nos.20/1J1 of Sasthirambakkam Village, both"))
    p = problems(db, rera_no="R2", village="Mannur", district="Kancheepuram", survey_numbers=["41/1"])
    assert len(p) == 1 and "2 villages (Mannur, Sasthirambakkam)" in p[0]["text"]


def test_warnings_reach_the_analysis_page(db, client):
    prepare(db, Layout(id="l1", analysis_id="a1", project_name="P", village="Nowhere", survey_numbers=["5/1"]))
    lay = client.get("/api/analyses/a1").json()["layouts"][0]
    assert lay["problems"][0]["level"] == "stop"
    lay2 = client.patch("/api/layouts/l1", json={"enabled": False}) and client.get("/api/analyses/a1").json()["layouts"][0]
    assert lay2["problems"] == []  # left out of the analysis: nothing to warn about


# ------------------------------------------------------------------ sold plots in a city EC
def deed(doc, seller, survey, plots=(), **kw):
    from app.models import ECEntry
    return ECEntry(serial=1, doc_no=doc, nature="Sale deed", property_type="Plot", reg_date=date(2025, 9, 20), executants=[seller], claimants=["Buyer " + doc],
                   consideration=5e6, area_sqft=1200, survey_extent=survey, plot_nos=list(plots), is_first_sale=False, overridden=False, **kw)


def sold(*deeds):
    from app.services.analytics import classify_first_sales
    classify_first_sales(list(deeds), dict(DEFAULTS), "Test Avenue", "Promoter Homes", date(2025, 7, 1), 21, ["T.S. 91/3", "T.S. 91/4", "56/2"])
    return [d.doc_no for d in deeds if d.is_first_sale]


def test_an_unrelated_house_on_the_same_city_number_is_not_a_sold_plot():
    house, land = deed("1", "Somebody", "156/1A1, 91 - 4950 SQUARE FEET", ["W 377"]), deed("2", "Another", "56, 59/2, 91/3 - 19682 SQUARE FEET")
    assert sold(house, land) == []


def test_plots_on_the_town_number_or_by_the_promoter_are_counted():
    assert sold(deed("1", "Somebody", "91/3 - 1200 SQUARE FEET", ["7"]), deed("2", "Promoter Homes", "91 - 1200 SQUARE FEET", ["8"])) == ["1", "2"]
    assert sold(deed("1", "Same Seller", "91 - 1200 SQUARE FEET", ["7"]), deed("2", "Same Seller", "91 - 1200 SQUARE FEET", ["8"])) == ["1", "2"]


# ------------------------------------------------------------------ which entries are about the layout itself
def test_entries_about_the_layout_come_first_and_say_why(db, client):
    from io import BytesIO

    from openpyxl import load_workbook

    db.query(ReraProject).update({"promoter": "Promoter Homes", "plots": 21})
    db.add(Layout(id="l1", analysis_id="a1", project_name="Test Avenue", rera_no="TN/29/Layout/1/2025", launched_units=21, survey_numbers=["T.S. 91/3", "T.S. 91/4", "56/2"]))
    rows = [("1/2024", "Somebody", "91 - 410 SQUARE FEET", [], ""), ("2/2024", "Somebody", "91/3 - 3678 SQUARE FEET", ["21"], ""), ("3/2024", "Somebody", "91 - 1200 SQUARE FEET", ["3"], "Test Avenue"),
            ("4/2024", "Promoter Homes", "91 - 1200 SQUARE FEET", ["9"], ""), ("5/2024", "Promoter Homes", "91/3 - 1200 SQUARE FEET", ["5"], "Green Meadows"),
            ("6/2024", "Somebody", "91/3 - 1200 SQUARE FEET", ["377"], ""), ("7/2024", "Somebody", "91/30 - 1200 SQUARE FEET", ["2"], "")]
    for i, (doc, seller, survey, plots, name) in enumerate(rows):
        e = deed(doc, seller, survey, plots, id=f"e{i}", analysis_id="a1", layout_id="l1", layout_name=name)
        e.nature = "Deposit of Title Deeds"
        db.add(e)
    db.commit()
    own = {e["doc_no"]: e["own"] for e in client.get("/api/analyses/a1/entries?layout_id=l1").json()}
    assert own == {"1/2024": "", "2/2024": "survey", "3/2024": "name", "4/2024": "promoter", "5/2024": "", "6/2024": "", "7/2024": ""}
    assert client.patch("/api/entries/e0", json={"is_first_sale": True}).status_code == 200  # a person says it counts
    assert {e["doc_no"]: e["own"] for e in client.get("/api/analyses/a1/entries").json()}["1/2024"] == "counted"
    ws = load_workbook(BytesIO(P.make_workbook("a1")))["EC entries"]
    got = [(r[2], r[-1]) for r in ws.iter_rows(min_row=2, values_only=True)]
    assert [d for d, a in got if a == "This layout"] == ["1/2024", "2/2024", "3/2024", "4/2024"] == [d for d, _ in got[:4]] and len(got) == 7
