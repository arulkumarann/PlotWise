"""Nearby layouts that are not on TNRERA's list: CMDA's approvals and the developments named on websites. All places and names are made up."""
from datetime import date, timedelta

import httpx
import pytest

from app.db import Base, engine, session_scope
from app.models import Analysis, AppSetting, Layout, Lead, OtherLayout, ReraProject, VillageSearch, now
from app.services import cmda, others, pipeline, web_layouts
from app.services.websearch import Hit
from app.settings_schema import DEFAULTS


@pytest.fixture(autouse=True)
def db_():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


def rera(reg, village, surveys, lat, lon, plots=20, name="", taluk="Alathur", district="Chengalpattu", text=""):
    return ReraProject(reg_no=reg, year=2022, reg_date=date(2022, 3, 1), project_name=name, name_norm=name.lower(), plots=plots, survey_numbers=surveys, village=village, taluk=taluk,
                       district=district, lat=lat, lon=lon, description=text, promoter="")


def other(key, village, surveys, **k):
    return OtherLayout(key=key, source="cmda", no=key.split(":")[1], village=village, survey_numbers=surveys, read_at=now(), **{"plots": 20, "year": 2024, "urls": [], **k})


def seed(db):
    """One village with plots numbered from west to east, and a village of the same name 60 km away."""
    db.add_all([rera("R1", "Testur", ["10/1"], 12.9001, 80.1001, name="Lotus Avenue"), rera("R2", "Testur", ["50/2A", "50/2B"], 12.9001, 80.1101, name="Rose Garden"),
                rera("R3", "Testoor Village", ["90"], 12.9001, 80.1201), rera("R4", "Testur", ["300/4"], 13.4001, 80.1501, taluk="Ponneri", district="Tiruvallur"),
                rera("R5", "Testur", ["320/4"], 13.4011, 80.1511, taluk="Ponneri", district="Tiruvallur"), rera("R6", "Onlyhere", ["7"], 12.9501, 80.2001)])


# ---------------------------------------------------------------- CMDA's pages and plans
PAPER = """<table><tr><th>SNo</th><th>Approval No.</th><th>Localbody</th><th>Village</th><th>Plan</th></tr>
<tr><td>1</td><td>20 / 2024</td><td>TestPU</td><td>Testur </td><td><a href="pdfs/layouts/2024/20 2024.pdf">View</a></td></tr>
<tr><td>2</td><td>21/2024</td><td>Test PU</td><td>Testur</td><td>-</td></tr></table>"""
ONLINE = """<table><tr><td>1</td><td>CMDA/PP/LAYOUT-1/0236/2024</td><td>OL-1</td><td>22-12-2025</td><td>Layout</td><td><a href="p/A/ApprovalLetter.pdf">L</a></td><td><a href="p/A/ApprovedPlan.pdf">P</a></td></tr>
<tr><td>2</td><td>CMDA/PP/HRB/0001/2025</td><td>OL-2</td><td>23-12-2025</td><td>High Rise</td><td><a href="p/B/ApprovedPlan.pdf">P</a></td></tr></table>"""


def test_the_two_lists():
    a, = cmda.paper_list(PAPER, 2024)
    assert (a["key"], a["body"], a["village"], a["url"]) == ("cmda:20/2024", "Test PU", "Testur", cmda.BASE + "pdfs/layouts/2024/20%202024.pdf")
    b, = cmda.online_list(ONLINE, 2025)
    assert (b["no"], b["approved"], b["year"]) == ("CMDA/PP/LAYOUT-1/0236/2024", date(2025, 12, 22), 2025) and b["url"].endswith("p/A/ApprovedPlan.pdf")


@pytest.mark.parametrize("text,want", [
    ("TOTAL EXTENT : 4338 SQ.M NO.OF.PLOTS : 16 Nos.PUBLIC PURPOSE KATTUR PANCHAYAT UNIONLAYOUT OF HOUSE SITES IN S.No: 15/1B1 OF TESTUR VILLAGE.SCALE : 1:800",
     {"surveys": ["15/1B1"], "village": "Testur", "plots": 16, "extent_sqft": 46694}),
    ("(1 TO 50) : 50 Nos.TOTAL NO. OF PLOTS= 78NOS. LAYOUT OF HOUSE SITES IN S.Nos: 538 / 2B2, 3AND 539 / 1B OFTESTUR - 'A' VILLAGE.SCALE", {"surveys": ["538/2B2", "3", "539/1B"], "village": "Testur A", "plots": 78}),
    ("SKETCH SHOWING THE SUB DIVISION OF PLOT LYING IN THE APPROVED LAYOUT P.P.D/L.O.No.30/2019 INS.Nos.303/1pt & 346/1pt OF TESTUR VILLAGE NO.OF.PLOTS (RESIDENTIAL) (93 TO 100) : 8", {"inside": True, "plots": 8, "village": "Testur"}),
    ("LAYOUT OF HOUSE SITES IN S.No: 519/2C2A (OLD S.No.77/1) OF TESTUR (PAKKAM-B) VILLAGE", {"surveys": ["519/2C2A"], "village": "Testur"}),
    ("VACANT LAND S.NO:191/1A2B EXISTING ROAD VILLAGE BOUNDARY", {})])
def test_reading_a_plan(text, want):
    got = cmda.read_plan(text)
    assert {k: got.get(k) for k in want} == want and (want or got == {})


def test_reading_a_letter_keeps_only_the_land():
    got = cmda.read_letter("To Thiru Somebody, 12 Some Street. Sub: laying out of house sites in the property comprised in S.No.482/7A3B, 7A3C & 8 of Testur - B Village, Alathur Taluk, Kancheepuram District, Limit")
    assert got == {"surveys": ["482/7A3B", "7A3C", "8"], "village": "Testur B", "taluk": "Alathur", "district": "Kancheepuram"}
    assert cmda.read_letter("comprised in T.S.No. 2/2, 2/3, Block No. 5, Ward C of Testur Village, Alathur Taluk, Tiruvallur District.")["village"] == "Testur"


# ---------------------------------------------------------------- is it on TNRERA's list, and where is it?
def test_the_same_land_in_two_spellings():
    assert others.same_land("181/1", "181/1A") and others.same_land("181", "181/4") and not others.same_land("181/1", "181/12") and not others.same_land("181/1", "18/1")
    assert others.village_key("Testur – ‘B’ Village") == others.village_key("of Testur") == "testur"


def test_registered_or_not():
    with session_scope() as db:
        seed(db)
        db.add(rera("R7", "Farpakkam", ["201/1", "201/2"], None, None, plots=44))
        db.add(rera("R8", "Testur", [], None, None, text="Layout in S.No. 77/1A 77/1B of Testur Village, near 12/9"))
        db.flush()
        P = others.Places(db)
        assert P.registration("Testur", ["50/2A"], 99) == "R2" and P.registration("Testoor", ["50/2"], None) == "R2"  # other spelling, divided later
        assert P.registration("Testur", ["50/3"], 33) == "" and P.registration("Testur", ["50/3"], 20) == "R2"  # same survey number: the plots decide
        assert P.registration("Nowhere", ["201/1", "201/2"], 44) == "R7" and P.registration("Nowhere", ["201/1", "201/2"], 9) == ""  # listed under another village
        assert P.registration("Testur", ["77/1B"], 5) == "R8"  # the number stands only in the text
        assert P.registration("Testur", [], 20) == ""


def test_the_portal_spells_it_with_another_first_letter():
    from app.models import GeoVillage
    from app.services import geo
    with session_scope() as db:
        for i, (v, sro) in enumerate([("Kerugambakkam", "Pammal"), ("Kerugambakkam", "Otherplace"), ("Korambakkam", "Pammal")]):
            db.add(GeoVillage(zone="Z", district="Tambaram", sro=sro, village=v, village_norm=geo.norm_place(v), zone_id="1", district_id="1", sro_id=str(i), village_id=str(i)))
        db.flush()
        got = geo.resolve_village(db, "of Gerugambakkam", "Pammal", "Kancheepuram")
        assert [(g["village"], g["sro"]) for g in got] == [("Kerugambakkam", "Pammal"), ("Kerugambakkam", "Otherplace")] and geo.resolve_village(db, "Nowhereville") == []


def test_the_villages_to_search():
    from types import SimpleNamespace as N
    rows = [N(village=v, taluk="T", district="D", distance_km=i) for i, v in enumerate(["C of Testur Town", "Block 7", "of Testur", "Ward 3", "Farpakkam ‘B’"])]
    assert [x["village"] for x in others_places(rows)] == ["Testur", "Farpakkam"]


def others_places(rows):
    from app.services import area_prices
    return area_prices.places_near(rows, limit=4)


def test_place_on_the_map():
    with session_scope() as db:
        seed(db)
        db.flush()
        P = others.Places(db)
        at = P.position("Onlyhere", "", "", [])
        assert (at["lat"], at["about_km"]) == (12.9501, 2.0)
        near = P.position("Testur", "Alathur", "", ["48/1"])
        assert (near["lon"], near["about_km"], near["taluk"]) == (80.1101, 0.5, "Alathur")
        assert P.position("Testur", "Alathur", "", ["T.S. 50/1"])["about_km"] == 2.0  # a town number says nothing about the order
        assert P.position("Testur", "", "", ["200"]) is None  # two villages of this name and nothing to tell them apart
        assert P.position("Testur", "", "", ["300/9"])["lat"] == 13.4001  # the number is there in only one of them
        P.bodies["ponneri pu"] = (13.39, 80.14)
        assert P.position("Testur", "", "", ["200"], "Ponneri PU")["lat"] > 13
        assert P.position("Unknownpuram", "", "", ["1"]) is None


def test_settle_marks_the_registered_ones_and_places_the_rest():
    with session_scope() as db:
        seed(db)
        db.add_all([other("cmda:1/2024", "Testur", ["10/1"], body="Alathur PU"), other("cmda:2/2024", "Testur", ["300/7"], body="Ponneri PU", plots=90), other("cmda:3/2024", "Testur", ["333"], body="Ponneri PU"),
                    other("cmda:4/2024", "Onlyhere", ["7/1"], body="X", inside=True)])
    with session_scope() as db:
        others.settle(db)
    with session_scope() as db:
        get = lambda k: db.get(OtherLayout, k)  # noqa: E731
        assert get("cmda:1/2024").rera_no == "R1" and get("cmda:2/2024").rera_no == "" and get("cmda:2/2024").lat == 13.4001 and get("cmda:2/2024").taluk == "Ponneri"
        assert get("cmda:4/2024").lat is None
        db.add(rera("R9", "Testur", ["333"], 13.4002, 80.1502, taluk="Ponneri"))  # registered later: it leaves the list
        db.flush()
        others.settle(db)
        assert get("cmda:3/2024").rera_no == "R9"


def site(pages, seen=None):
    def f(req):
        if seen is not None:
            seen.append(str(req.url))
        hit = next((v for k, v in pages.items() if str(req.url).endswith(k)), None)
        return httpx.Response(404) if hit is None else httpx.Response(hit) if isinstance(hit, int) else httpx.Response(200, content=hit)
    return httpx.Client(transport=httpx.MockTransport(f))


def test_reading_cmda_goes_on_where_it_stopped(monkeypatch):
    monkeypatch.setattr(cmda, "pdf_text", lambda b: b[4:].decode())
    with session_scope() as db:
        seed(db)
    plan = b"%PDFLAYOUT OF HOUSE SITES IN S.Nos: 52/1 OF TESTUR VILLAGE NO.OF.PLOTS : 30 Nos"
    letter = b"%PDFcomprised in S.No.320/9 of Testur Village, Ponneri Taluk, Thiruvallur District, Limit"
    pages = {"ApprovedLayout/2024.htm": PAPER.encode(), f"Details/{date.today().year}.html": ONLINE.encode(), "20%202024.pdf": 500, "A/ApprovedPlan.pdf": b"%PDFNO.OF.PLOTS : 41 Nos", "A/ApprovalLetter.pdf": letter}
    assert others.sync_cmda(c=site(pages), gap=0) == 1
    with session_scope() as db:
        a, b = db.get(OtherLayout, "cmda:20/2024"), db.get(OtherLayout, "cmda:CMDA/PP/LAYOUT-1/0236/2024")
        assert (a.read_at, a.tries) == (None, 1) and (b.plots, b.survey_numbers, b.taluk, b.lat) == (41, ["320/9"], "Ponneri", 13.4011) and others.waiting(db) == 1
    seen = []
    assert others.sync_cmda(c=site(pages | {"20%202024.pdf": plan}, seen), gap=0) == 1
    assert not any("ApprovedPlan" in u for u in seen) and not any("/2021.htm" in u for u in seen)  # read once; old years are not asked for again
    with session_scope() as db:
        a = db.get(OtherLayout, "cmda:20/2024")
        assert (a.plots, a.survey_numbers, a.rera_no, a.lat) == (30, ["52/1"], "", None)  # two villages have this name and the plan does not say which: no place instead of a wrong one
        assert others.counts(db) == {"cmda": 2, "cmda_left": 0, "other": 2, "web": 0}
        assert others.label(a) == "CMDA layout 20/2024, Testur" and others.label(db.get(OtherLayout, "cmda:CMDA/PP/LAYOUT-1/0236/2024")) == "CMDA layout 0236/2024, Testur"


def test_cmda_down_is_an_error_and_keeps_what_is_there():
    with pytest.raises(cmda.CmdaError):
        others.sync_cmda(c=site({}), gap=0)
    with session_scope() as db:
        assert others.list_read_at(db) is None


def test_the_background_read(monkeypatch):
    monkeypatch.setattr(pipeline, "_cmda_tried", 0.0)
    jobs = []
    start = lambda key, fn: jobs.append(key) or True  # noqa: E731
    assert not pipeline.keep_cmda_current(start)  # TNRERA's list comes first
    with session_scope() as db:
        seed(db)
    assert pipeline.keep_cmda_current(start) and jobs == ["sync:cmda"] and not pipeline.keep_cmda_current(start)  # not twice within an hour
    monkeypatch.setattr(pipeline, "_cmda_tried", 0.0)
    with session_scope() as db:
        db.add(AppSetting(key=others._LIST_READ, value=now().isoformat()))
    assert not pipeline.keep_cmda_current(start)
    with session_scope() as db:
        db.add(AppSetting(key="nearby.max_other", value=0))
        db.merge(AppSetting(key=others._LIST_READ, value=(now() - timedelta(days=9)).isoformat()))
    assert not pipeline.keep_cmda_current(start)  # switched off


# ---------------------------------------------------------------- names on websites
@pytest.mark.parametrize("name,ok", [("Senthil Garden", True), ("Jains Adarsh Avenue Phase II", True), ("Residential Plots in Testur", False), ("Testur Main Road", False), ("CMDA Approved Plots", False),
                                     ("RG Nagar, Testur", True), ("Plot", False), (None, False), ("Sri Nagar", False)])
def test_a_name_or_just_words(name, ok):
    assert bool(web_layouts.real_name(name, "Testur")) is ok


def test_only_what_stands_on_a_page_is_kept():
    hits = [Hit("Senthil Garden in Testur", "https://a.com/1", "Senthil Garden by Maker Homes, 60 plots, S.No. 52/1, CMDA approved 20/2024", "", "x"), Hit("Plots in Testur", "https://b.com/2", "Senthil  Garden resale", "", "x")]
    raw = [{"name": "Senthil Garden", "village": "Testur", "developer": "Maker Homes", "plots": 60, "survey_numbers": ["52/1", "99/9"], "approval_no": "20/2024", "year": 2031},
           {"name": "Invented Park Lane", "village": "Testur"}, {"name": "Plots in Testur"}, "nonsense"]
    x, = web_layouts.find("Testur", "Alathur", "", "jina", "m", ask=lambda p, m: raw, hits=hits)
    assert (x["name"], x["developer"], x["plots"], x["survey_numbers"], x["no"], x["year"], x["seen"]) == ("Senthil Garden", "Maker Homes", 60, ["52/1"], "20/2024", None, 2)


def test_the_price_of_its_own_adverts():
    hits = [Hit("Senthil Garden in Testur", "https://a.com/1", "Senthil Garden plots: 1,200 sqft for Rs 78 Lac. Another 900 sqft, Rs 60.3 Lac", "", "x"), Hit("Flats in Testur", "https://b.com/2", "Rs 9,000 per sqft", "", "x")]
    ad = lambda page, size, price, **k: {"page": page, "size": size, "size_unit": "sqft", "price": price, "price_scale": "lakh", "per_sqft": None, **k}  # noqa: E731
    ask = lambda ads: lambda p, m: [{"name": "Senthil Garden", "village": "Testur", "adverts": ads}]  # noqa: E731
    price = lambda ads: web_layouts.find("Testur", "", "", "jina", "m", ask=ask(ads), hits=hits)[0]["price"]  # noqa: E731
    got = price([ad(1, 1200, 78), ad(1, 900, 60.3), ad(1, 1000, 30), ad(2, None, None, per_sqft=9000)])  # the third is invented, the fourth stands on a page about something else
    assert (got["text"], got["url"]) == ("6500-6700", "https://a.com/1")
    assert price([ad(1, 1000, 30)]) is None and price(None) is None and price("x") is None


def found(name, **k):
    return {"name": name, "village": "Testur", "developer": "", "plots": None, "survey_numbers": [], "rera_no": "", "no": "", "year": None, "urls": ["https://a.com/1", "javascript:x"], "seen": 1, **k}


def test_website_names_that_are_registered_are_left_out():
    with session_scope() as db:
        seed(db)
        db.add(other("cmda:20/2024", "Testur", ["52/1"], plots=60, lat=12.9001, lon=80.1101, about_km=0.5))
        db.add_all([rera("N1", "Nextvillage", ["4"], 12.91, 80.12, name="Some Other Place"), rera("N2", "Nextvillage", ["5"], None, None, name="Happy Nest")])
        db.flush()
        r = others.save_found(db, "Testur", "Alathur", "Chengalpattu", [found("Lotus Avenue Phase 2"), found("Senthil Garden", plots=60), found("Green Park Lane", rera_no="R 9"), found("Kandhan Nagar", village="Testur, Alathur"),
                                                                            found("Far Away Park", village="Bypass Road"), found("RR Happy Nest Phase 2")])
        db.flush()
        get = lambda n: db.query(OtherLayout).filter_by(source="web", name=n).one()  # noqa: E731
        assert r == {"found": 6, "new": 3} and get("Lotus Avenue Phase 2").rera_no == "R1" and get("Green Park Lane").rera_no
        assert get("RR Happy Nest Phase 2").rera_no == "N2"  # registered in the next village, without a map point
        assert get("Senthil Garden").same_as == "cmda:20/2024" and others.label(db.get(OtherLayout, "cmda:20/2024")) == "Senthil Garden"  # one layout, two sources
        k = get("Kandhan Nagar")
        assert (k.lat, k.about_km, k.urls, k.rera_no) == (12.9001, 2.0, ["https://a.com/1"], "")
        rows = others.nearby(db, 12.9, 80.11, 5, DEFAULTS)
        assert sorted(others.label(o) for _, o in rows) == ["Far Away Park", "Kandhan Nagar", "Senthil Garden"]
        assert get("Far Away Park").about_km == others.UNSURE_KM and "Far Away Park" not in [o.name for _, o in others.pick(rows, 9)]  # a place nobody knows: listed, its price is not used


def test_which_ones_join_and_the_rules():
    with session_scope() as db:
        at = {"lat": 12.9, "lon": 80.1, "about_km": 1.0}
        db.add_all([other("cmda:1/2024", "T", ["1"], **at), other("cmda:2/2024", "T", ["2"], **at), other("cmda:3/2024", "T", ["3"], **{**at, "lat": 12.92}), other("cmda:4/2015", "T", ["4"], year=2015, **{k: v for k, v in at.items()}),
                    other("cmda:5/2024", "T", ["5"], plots=3, **at), other("cmda:6/2024", "T", ["6"], name="Named One", **{**at, "lat": 12.95}), other("cmda:7/2024", "T", ["7"], rera_no="R1", **at)])
        db.flush()
        rows = others.nearby(db, 12.9, 80.1, 10, DEFAULTS)
        assert [o.key for _, o in rows] == ["cmda:1/2024", "cmda:2/2024", "cmda:3/2024", "cmda:6/2024"]
        assert [o.key for _, o in others.pick(rows, 2)] == ["cmda:1/2024", "cmda:6/2024"]  # a named one first, then the nearest
        assert len(others.pick(rows, 9)) == 4 and others.pick(rows, 0) == []
        db.add(other("web:priced:t", "T", [], name="Priced One", price="6500", price_url="https://a.com/1", **{**at, "lat": 12.935}))
        db.add(other("web:near:t", "T", [], name="Nearer, no price", **at))
        db.flush()
        got = others.pick(others.nearby(db, 12.9, 80.1, 10, DEFAULTS), 1)
        assert [o.name for _, o in got] == ["Priced One"]
        lay = others.new_layout("a", *got[0])
        assert lay.current_bsp == "6500" and lay.provenance["current_bsp"]["url"] == "https://a.com/1"


def test_the_next_village_knows_the_number():
    with session_scope() as db:
        seed(db)
        db.add(rera("R8", "Farpakkam", ["4"], 12.91, 80.12))
        db.flush()
        assert others.save_found(db, "Testur", "Alathur", "", [found("Leela Garden")])["new"] == 1
        assert others.save_found(db, "Farpakkam", "Alathur", "", [found("LEELA GARDEN", village="Farpakkam", rera_no="TN/1/Layout/1/2025")])["new"] == 0
        assert {o.rera_no for o in db.query(OtherLayout).all()} == {"TN/1/Layout/1/2025"}


# ---------------------------------------------------------------- in a lead's analysis
def lead_with_analysis():
    with session_scope() as db:
        seed(db)
        a = Analysis(name="x", subject_name="x", subject_lat=12.9, subject_lon=80.11, radius_km=10)
        db.add(a)
        db.flush()
        db.add(Layout(analysis_id=a.id, project_name="Rose Garden", rera_no="R2", distance_km=0.1, sort=0))
        db.add(Lead(contact="919000000001", analysis_id=a.id, lat=12.9, lon=80.11))
        db.add(other("cmda:20/2024", "Testur", ["52/1"], lat=12.9001, lon=80.1101, about_km=0.5, approved=date(2024, 5, 1)))
        return a.id


def test_a_lead_gets_the_other_layouts(monkeypatch):
    import threading

    aid = lead_with_analysis()
    asked = []
    monkeypatch.setattr(pipeline.websearch, "chain", lambda s: "jina")
    monkeypatch.setattr(pipeline, "env", lambda: type("E", (), {"has_gemini": True})())
    monkeypatch.setattr(web_layouts, "find", lambda v, *a, **k: asked.append(v) or [found("Kandhan Nagar", plots=25), found("Rose Garden")])
    s = {**DEFAULTS, "nearby.max_other": 3}
    ids = pipeline.other_layouts(aid, s, threading.Event())
    assert len(ids) == 2 and asked == ["Testur"]
    assert pipeline.other_layouts(aid, s, threading.Event()) == [] and asked == ["Testur"]  # searched lately, and nothing new to add
    with session_scope() as db:
        lays = {l.project_name: l for l in db.query(Layout).filter_by(analysis_id=aid).all()}
        c, w = lays["CMDA layout 20/2024, Testur"], lays["Kandhan Nagar"]
        assert (c.source, c.other_key, c.survey_numbers, c.launch_date) == ("cmda", "cmda:20/2024", ["52/1"], date(2024, 5, 1)) and others.nameless(c)
        assert (w.source, w.launched_units, w.provenance["project_name"]["source"]) == ("web", 25, "found") and not others.nameless(w)
        y = others.new_layout(aid, 1.0, other("cmda:9/2023", "Testur", ["9"], year=2023, lat=1.0, lon=1.0, about_km=0.3))
        assert y.launch_date == date(2023, 1, 1) and y.provenance["launch_date"]["year_only"] and "year_only" not in c.provenance["launch_date"] and y.provenance["lat"]["about_km"] == 0.3
        assert pipeline._registration(db, c).reg_date == date(2024, 5, 1) and pipeline._registration(db, w) is None
        assert db.query(VillageSearch).one().found == 2
        w.plan = [{"villages": [{"village": "Testur", "surveys": []}]}]
        assert pipeline.plan_check.problems(db, w) == []  # price only: nothing to repair


def test_named_only_and_switched_off(monkeypatch):
    import threading

    aid = lead_with_analysis()
    assert pipeline.other_layouts(aid, {**DEFAULTS, "nearby.max_other": 0}, threading.Event()) == []
    assert pipeline.other_layouts(aid, {**DEFAULTS}, threading.Event(), named_only=True) == []  # a website refresh adds no layout that needs an EC
    monkeypatch.setattr(pipeline.websearch, "chain", lambda s: "jina")
    monkeypatch.setattr(pipeline, "env", lambda: type("E", (), {"has_gemini": True})())

    def broken(*a, **k):
        raise pipeline.websearch.SearchError("Jina search failed: HTTP 402 x")
    monkeypatch.setattr(web_layouts, "find", broken)
    assert len(pipeline.other_layouts(aid, {**DEFAULTS}, threading.Event())) == 1  # the websites failed: CMDA's layout still joins


def test_the_lead_page_lists_them(client):
    with session_scope() as db:
        seed(db)
        db.add(other("cmda:20/2024", "Testur", ["52/1"], lat=12.9001, lon=80.1101, about_km=0.5, url="https://x.gov.in/a.pdf"))
        L = Lead(contact="919000000001", lat=12.9, lon=80.11)
        db.add(L)
        db.flush()
        lid = L.id
    d = client.get(f"/api/leads/{lid}/nearby").json()
    o, = d["others"]
    assert d["others_total"] == 1 and (o["name"], o["source"], o["about_km"], o["state"], o["surveys"]) == ("CMDA layout 20/2024, Testur", "cmda", 0.5, "", 1)
    assert client.get("/api/meta").json()["counts"]["other"] == 1
    assert client.post("/api/data/nothing/sync").status_code == 404
