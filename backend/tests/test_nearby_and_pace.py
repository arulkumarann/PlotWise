"""Layouts since 2020 (TNRERA's older pages), which deeds are sales of a layout, the selling speed, and leads catching up with new layouts."""
from datetime import date
from types import SimpleNamespace as NS

import pytest

from app.db import SessionLocal
from app.models import Analysis, AppSetting, ECEntry, ECTask, Layout, Lead, LeadLog, ReraProject
from app.services import analytics as A
from app.services import lead_ec, pace, pipeline
from app.services import tnrera as T
from app.services.deed_names import name_match, same_person
from app.settings_schema import DEFAULTS, effective


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        yield s


# ------------------------------------------------------------------ TNRERA's plain pages of 2020 to 2023
def line(reg, details, place="", status="Completed"):
    return f"<tr><td>1</td><td>{reg}</td><td>M/s. Test Homes, No.1, Chennai</td><td>{details}</td><td>approved</td><td>31.12.2023</td><td><a href='x'>Form A</a> {place}</td><td>{status}</td></tr>"


PAGE = "<table><tr><th>S.No.</th></tr>" + "".join([
    line("TN/01/Layout/0101/2022 dated 11/03/2022", "Project Name: “Lake Garden Phase-II” - Registration of Layout house sites with 16 Plots comprised in S.No.110/2A, 2B &amp; 111 of Orathur Village, Kundrathur Taluk, Kancheepuram District.",
         "Location of Site: Latitude-12º51’28.5”N; Longitude-80º01’14.0”E;"),
    line("TN/01/Layout/0102/2022 dated 12/03/2022", "Layout of house sites with 86 Regular Plots + 23 EWS Plots (Total 109 Plots) comprised in New S.No.350/1, 2 of Orathur Village, Kundrathur Taluk, Kancheepuram District.",
         "Location of Site: Latitude-12º85’86.2”N; Longitude-80º02’10.4”E;"),
    line("TN/01/Layout/0103/2022 dated 13/03/2022", "Project Name: “Rough Spot” - Layout of house sites with 20 Plots comprised in S.No.5 of Orathur Village, Kundrathur Taluk, Kancheepuram District.", "Latitude-12º51’N; Longitude-80º01’E;"),
    line("TN/01/Layout/0104/2022 dated 14/03/2022 (This Registration revises the earlier Registration given in Registration No. TN/01/Layout/0103/2022 dated 13/03/2022)", "Project Name: “Rough Spot” - Layout of house sites with 25 Plots comprised in S.No.5 of Orathur Village, Kundrathur Taluk, Kancheepuram District."),
]) + "</table>"


def test_an_old_page_is_read_into_the_same_shape_as_the_new_list():
    a, b, c, d = T.parse_old_page(PAGE)
    assert (a["reg_no"], a["reg_date"], a["year"], a["project_name"], a["plots"]) == ("TN/01/Layout/0101/2022", date(2022, 3, 11), 2022, "Lake Garden Phase-II", 16)
    assert (a["village"], a["taluk"], a["district"], T.base_surveys(a["survey_numbers"])) == ("Orathur", "Kundrathur", "Kancheepuram", ["110", "111"])
    assert b["project_name"] == "" and b["plots"] == 109 and T.base_surveys(b["survey_numbers"]) == ["350"]
    assert c["places"] == [] and d["replaces"] == "TN/01/Layout/0103/2022"


def test_a_location_typed_in_degrees_or_as_a_decimal_is_told_apart():
    assert T.old_location("Latitude-12º51’28.5”N; Longitude-80º01’14.0”E;")[0] == (12.857917, 80.020556)
    assert T.old_location("Latitude-12º85’86.2”N; Longitude-80º02’10.4”E;") == [(12.85862, 80.02104)]  # 85 minutes do not exist
    assert T.old_location("Latitude-12.050936’N; Longitude-78.309378’E;") == [(12.050936, 78.309378)]
    assert T.old_location("Latitude-13°6’N; Longitude-80°5’E;") == [] and T.old_location("Completed") == []  # up to 2 km off
    rows = [{"village": "Orathur", "taluk": "Kundrathur", "district": "K", "places": T.old_location("Latitude-12º51’28.5”N; Longitude-80º01’14.0”E;")} for _ in range(2)]
    near_decimal = [("Orathur", "Kundrathur", "K", 12.5129, 80.0114)] * 5
    T.settle_places(rows, near_decimal)
    assert (rows[0]["lat"], rows[0]["lon"]) == (12.51285, 80.0114)  # both readings are possible: the one in its village wins


@pytest.mark.parametrize("raw,want", [("R.S.Nos.289/2A1A", "289/2A1A"), ("NewSurveyNo.12/3", "12/3"), ("T.S.No:7", "7"), ("comprisedinSurveyNo:592/2", "592/2"), ("2A1B", "2A1B"), ("192/1A", "192/1A")])
def test_words_before_a_survey_number_are_cut_off(raw, want):
    assert T.survey_token(raw) == want


def test_survey_numbers_saved_with_words_still_give_an_ec_search():
    assert T.base_surveys(["R.S.Nos.289/2A1A", "2A1B1", "2A1C"]) == ["289"]


@pytest.mark.parametrize("text,want", [("with 62 Plots comprised", 62), ("sites (Total 109 Plots)", 109), ("with 35 Regular Plots + 20 EWS Plots in", 55), ("Total No. of Plots - 202 +", 202), ("Layout of house sites in S.No.4", None)])
def test_plot_counts(text, want):
    assert T.plots_in(text) == want


def rera(db, reg, km, plots=40, day=date(2025, 11, 14), name=None, village="Orathur", lat=12.85, lon=80.02, **kw):
    db.add(ReraProject(reg_no=reg, reg_date=day, year=day.year, project_name=f"LAYOUT {reg}" if name is None else name, name_norm=reg.lower(), plots=plots, promoter="M/s. Retreat Homes",
                       lat=lat + km / 110.574 if lat else None, lon=lon if lat else None, village=village, taluk="Kundrathur", district="Kancheepuram",
                       **{"survey_numbers": ["174/2A"], **kw}))


def test_new_layouts_unknown_plot_counts_and_nameless_ones_are_picked_by_distance(db):
    rera(db, "NEW", 0.8, day=date.today()), rera(db, "NOCOUNT", 1.1, plots=None), rera(db, "NONAME", 1.4, name=""), rera(db, "TINY", 0.3, plots=4)
    rera(db, "OLD", 0.2, day=date(2019, 5, 1)), rera(db, "FAR", 3.0), rera(db, "NOPLACE", 0, lat=None), rera(db, "ELSEWHERE", 0, lat=None, village="Kayar")
    db.commit()
    rows, picks = T.pick(db, 12.85, 80.02, 10, {**effective(db), "nearby.max_layouts": 3})
    assert [p.reg_no for _, p in rows] == ["TINY", "NEW", "NOCOUNT", "NONAME", "FAR"] and picks == {"NEW", "NOCOUNT", "NONAME"}
    assert T.display_name(db.get(ReraProject, "NONAME")) == "Layout at S.No. 174/2A, Orathur"
    assert [p.reg_no for p in T.unplaced(db, rows, 2020)] == ["NOPLACE"]


def test_the_older_years_are_read_once_and_the_list_refreshes_itself(db, monkeypatch):
    new = {**T.parse_old_page(PAGE)[0], "reg_no": "TNRERA/1/LO/1/2026", "reg_date": date(2026, 1, 5), "year": 2026, "lat": 12.857, "lon": 80.021}
    new.pop("places"), new.pop("replaces")
    asked, old = [], []
    monkeypatch.setattr(T, "scrape_rera", lambda p, headless, years: asked.append(years) or [dict(new)])
    monkeypatch.setattr(T, "OLD_YEARS", (2022,))

    def old_years(years, known, progress):
        old.append(list(years))
        rows = T.parse_old_page(PAGE)
        gone = {r["replaces"] for r in rows if r["replaces"]}
        rows = [r for r in rows if r["reg_no"] not in gone]
        [r.pop("replaces") for r in rows]
        return T.settle_places(rows, known)

    monkeypatch.setattr(T, "fetch_old_years", old_years)
    monkeypatch.setattr(pipeline, "_rera_tried", 0.0)
    now_s = [1e9]
    go = lambda: pipeline.keep_rera_current(lambda _k, fn: fn(None) or True, lambda: now_s[0])  # noqa: E731
    assert go() is False  # nothing downloaded yet: the first analysis or the Sync button does that
    pipeline.sync_rera()
    assert old == [[2022]] and db.query(ReraProject).count() == 4 and db.get(ReraProject, "TN/01/Layout/0103/2022") is None  # the revised one is not kept twice
    assert db.get(ReraProject, "TN/01/Layout/0101/2022").lat == pytest.approx(12.8579, abs=1e-3)
    assert go() is False  # just read
    db.get(AppSetting, "_rera_read_at").value = "2026-01-01T00:00:00"
    db.commit()
    assert go() is True and asked[-1][0] == str(date.today().year) and old == [[2022]]  # only this year again
    db.expire_all()
    assert "TNRERA list read" in db.query(LeadLog).order_by(LeadLog.id.desc()).first().message
    monkeypatch.setattr(T, "scrape_rera", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("site down")))
    db.get(AppSetting, "_rera_read_at").value = "2026-01-01T00:00:00"
    db.commit()
    assert go() is False  # tried less than an hour ago
    now_s[0] += 3700
    assert go() is True and db.query(ReraProject).count() == 4  # a failure keeps the list we have
    assert "_rera_read_at" not in effective(db)


# ------------------------------------------------------------------ which deeds are sales of the layout
@pytest.mark.parametrize("deed,project,want", [
    ("Krishna Nagar II", "KRISHNA NAGAR II", True), ("கிருஷ்ணா நகர்", "KRISHNA NAGAR II", True), ("எஸ்.எஸ்.கார்டன்", "SS GARDEN", True), ("S AND P PARK SQUARE", "S&P PARK SQUARE", True),
    ("ADITHYA NAGAR EXTENSION", "ADITYA NAGAR EXTENSION", True), ("ேக ஜி கிங்டம் ஆப் ஜாய்", "Kingdom of Joy changed to KG Kingdom of Joy", True),
    ("ADP DREAM CITY", "CAPITAL CITY", False), ("பத்மாவதி நகர்", "CAPITAL CITY", False), ("SRI RAJA NAGAR", "NAMMAZHVAR THOTTAM - II", False), ("", "CAPITAL CITY", None)])
def test_layout_names_in_deeds(deed, project, want):
    assert name_match(deed, project) is want


def test_the_promoter_is_recognised_as_a_seller():
    p = "M/s.RETREAT HOMES Rep by its Partner S.Senthilkumar, Flat F3, Anna Nagar, Chennai"
    assert same_person("RETREAT HOMES", p) and same_person("S SENTHILKUMAR", p) and not same_person("R. Kannan", p) and not same_person("ANNA NAGAR", p)


def deed(i, day, seller="Old Owner", plot=None, name="", survey="174/2A1", buyer=None):
    return NS(serial=i, reg_date=day, executants=[seller], claimants=[buyer or f"Buyer {i}"], plot_nos=[plot] if plot else [], layout_name=name, survey_extent=survey, nature="Sale deed",
              property_type="Plot", consideration=1e6, market_value=None, area_sqft=1000.0, is_first_sale=False, overridden=False)


def test_only_sales_of_this_layout_after_its_registration_are_counted():
    since, later = date(2025, 11, 14), date(2026, 2, 1)
    es = [deed(1, date(2024, 1, 5), plot="1"),                                         # before the layout existed
          deed(2, later, "Retreat Homes", "1", survey="999/1"),                          # the promoter sells
          deed(3, later, "Land Owner", "2", "SERASA RETREAT", "999/1"),                  # names the layout
          deed(4, later, "Land Owner", "3", survey="999/1"),                             # the same seller, no name
          deed(5, later, "Somebody", "4", survey="174/2A7"),                             # on the registered survey number
          deed(6, later, "Neighbour", "5", survey="174/9"),                              # another part of that survey: not ours
          deed(7, later, "Neighbour", "6", "LAKE VIEW CITY", "174/2A3"),                 # names another layout
          deed(8, date(2026, 5, 1), "Buyer 2", "1", survey="174/2A1", buyer="X"),       # plot 1 sold again
          deed(9, later, "Neighbour", "88", survey="174/2A5"),                           # a plot number this layout does not have
          deed(10, later, "Land Owner", "7", "SERASA RETREAT", "999/1")]
    info = A.classify_first_sales(es, DEFAULTS, "SERASA RETREAT", "M/s.RETREAT HOMES, Flat F3", since, 63, ["174/2A", "2B", "177/1"])
    assert [e.serial for e in es if e.is_first_sale] == [2, 3, 4, 5, 10]
    assert (info["before"], info["other_layout"], info["resale"], info["over"]) == (1, 1, 1, False)


def test_more_sales_than_plots_falls_back_to_deeds_that_are_certain():
    day = date(2026, 2, 1)
    es = [deed(1, day, "Neighbour", "1", "HARMONIA", "9/1")] + [deed(i, day, "Neighbour", str(100 + i), survey="9/1") for i in range(2, 40)]
    info = A.classify_first_sales(es, DEFAULTS, "HARMONIA - II", "", date(2025, 1, 1), 24, ["5/1"])
    assert info["strict"] and [e.serial for e in es if e.is_first_sale] == [1]


def test_a_plot_is_counted_once_and_months_are_kept():
    es = [deed(1, date(2026, 1, 5), plot="112 A"), deed(2, date(2026, 1, 9), plot="9 EASTERN PART"), deed(3, date(2026, 3, 2), plot="112A"), deed(4, date(2026, 3, 9), plot="14")]
    A.classify_first_sales(es, DEFAULTS)
    m = A.compute_metrics(es, DEFAULTS)
    assert m["total_sold"] == 3 and m["months"] == {"2026-01": 2, "2026-03": 1} and m["month_ppsf"]["2026-01"] == 1000


# ------------------------------------------------------------------ the selling speed
def lay(i, plots, months, since, until="2026-12-28", **m):
    ks = sorted(months)
    return NS(id=i, launched_units=plots, metrics={"months": months, "month_ppsf": {k: 1500 for k in ks}, "total_sold": sum(months.values()), "since": since, "until": until,
                                                   "first_sale": (ks or [since])[0] + "-05", "last_sale": (ks or [since])[-1] + "-05", **m})


def test_speed_is_that_of_a_new_layout_over_the_months_its_ec_covers():
    old = lay("old", 200, {**{f"2024-{k:02d}": 10 for k in range(1, 13)}, "2025-06": 1}, "2024-01-10")  # 120 in its first year, then almost nothing
    short = lay("short", 100, {"2025-05": 6, "2025-06": 6}, "2025-05-02", until="2025-07-30")            # the portal's data stops in July 2025: 2 full months
    done = lay("done", 8, {"2026-01": 4, "2026-02": 4}, "2026-01-03")                                    # sold out in 2 months
    n = pace.nearby([old, short, done, lay("none", 50, {}, "2025-01-01"), lay("mixed", 24, {"2026-01": 9}, "2025-01-01", unsure=True), lay("gone", 9, {}, "2025-01-01", no_data=True)], date(2026, 12, 29))
    assert n["per_layout"] == {"old": 10.0, "short": 6.0, "done": 4.0}
    assert n["each"] == round((120 + 12 + 8) / (12 + 2 + 2), 2) and (n["layouts"], n["no_sales"], n["unsure"]) == (3, 1, 1)
    assert n["months"][-1]["month"] == "2026-11" and len(n["months"]) == 24 and {x["month"]: x["sold"] for x in n["months"]}["2026-02"] == 4


def test_a_layout_registered_this_month_has_no_speed_yet():
    assert pace.nearby([lay("a", 60, {"2026-12": 3}, "2026-12-02")], date(2026, 12, 29))["each"] is None


def test_selling_sooner_than_a_year_is_more_profit_per_month():
    fast, slow = pace.for_land(60, {"each": 10}, 48.0, 2500), pace.for_land(60, {"each": 2}, 48.0, 2500)
    assert (fast["months"], fast["per_month"], fast["per_year"], fast["early"]) == (6, 8.0, 96, True)
    assert (slow["months"], slow["per_month"], slow["per_year"], slow["early"]) == (30, 1.6, 19, False)
    assert [(p["n"], p["sold"], p["total"], p["profit"]) for p in fast["plan"]][-2:] == [(5, 10, 50, 40.0), (6, 10, 60, 48.0)]
    assert sum(p["sold"] for p in slow["plan"]) == 60
    assert "in about 6 months, before 1 year: 8% profit a month" in pace.sentence({**fast, "plots": 60}) and "later than 1 year: only 1.6% profit a month" in pace.sentence({**slow, "plots": 60})
    loss = pace.for_land(60, {"each": 10}, -20.0, 2500)
    assert loss["per_month"] is None and "profit" not in pace.sentence({**loss, "plots": 60})
    assert pace.for_land(60, {"each": None}, 48.0, 2500)["months"] is None and pace.sentence({"months": None}) == ""


# ------------------------------------------------------------------ stored analyses
def analysed(db):
    rera(db, "FAR", 2.6, name="KAILASH NAGAR"), rera(db, "SERASA", 0.8, plots=63, name="SERASA RETREAT", survey_numbers=["174/2A"])
    db.add(Analysis(id="a1", name="Lead: X", status="review", subject_lat=12.85, subject_lon=80.02))
    db.flush()
    db.add(Layout(id="far", analysis_id="a1", sort=0, project_name="KAILASH NAGAR", rera_no="FAR", distance_km=2.6, launched_units=40, metrics={"units": {}, "total_sold": 0}))
    db.add(Lead(id="l1", contact="919000000001", mediator_name="X", deal_type="OR", ask_per_sqft=900.0, extent_sqft=4 * 43560.0, lat=12.85, lon=80.02, analysis_id="a1", ec_status="review"))
    db.flush()
    db.add(ECTask(id="t1", analysis_id="a1", layout_id="far", zone="z", district="d", sro="s", items=[], status="done", start_date="01-Jan-2010", end_date="28-Dec-2026", signature="x"))
    db.commit()


def test_running_a_lead_again_adds_layouts_registered_since_and_keeps_the_letters_in_order(db):
    analysed(db)
    jobs = []
    ok, msg = lead_ec.start_ec("l1", lambda aid, fn: jobs.append(aid) or True)
    db.expire_all()
    ls = db.query(Layout).order_by(Layout.sort).all()
    assert ok and msg == "Started again: 2 layouts, 1 of them new" and [l.project_name for l in ls] == ["SERASA RETREAT", "KAILASH NAGAR"]  # nearest = A
    assert db.query(ECTask).count() == 1  # the finished search is kept: no CAPTCHA is asked twice


def test_plots_sold_are_counted_again_after_the_update(db):
    analysed(db)
    row = dict(analysis_id="a1", layout_id="far", task_id="t1", nature="Sale deed", property_type="Plot", consideration=1e6, area_sqft=1000.0, executants=["Retreat Homes"], claimants=["B"])
    db.add_all([ECEntry(serial=1, reg_date=date(2020, 1, 1), plot_nos=["1"], **row), ECEntry(serial=2, reg_date=date(2026, 1, 1), plot_nos=["1"], **row)])
    db.commit()
    assert pipeline.recount_old() == 1 and pipeline.recount_old() == 0
    db.expire_all()
    m = db.get(Layout, "far").metrics
    assert m["total_sold"] == 1 and m["left_out"]["before"] == 1 and (m["since"], m["until"], m["partial"], m["no_data"]) == ("2025-11-14", "2026-12-28", False, False)


def test_a_village_without_portal_data_is_not_zero_sales(db):
    analysed(db)
    t = db.get(ECTask, "t1")
    t.status, t.message = "empty", "No portal data for this period: requested period starts 25-Nov-2009 but the portal's data ends 10-Aug-1986"
    db.commit()
    assert pipeline.recompute_layout(db, db.get(Layout, "far"), effective(db))["no_data"] is True


# ------------------------------------------------------------------ the website and the Excels
def sold_out_story(db):
    """An analysed lead whose one nearby layout sold 24 plots, two a month, since its registration in January 2025."""
    from app.services import lead_class
    analysed(db)
    db.get(ReraProject, "FAR").reg_date = date(2025, 1, 6)
    for i in range(24):
        db.add(ECEntry(analysis_id="a1", layout_id="far", task_id="t1", serial=i, nature="Sale deed", property_type="Plot", reg_date=date(2025, 1 + i // 2, 9), consideration=2_000_000,
                       area_sqft=1000.0, executants=["Retreat Homes"], claimants=[f"B{i}"], plot_nos=[str(i + 1)], survey_extent="174/2A"))
    db.commit()
    pipeline.recompute_layout(db, db.get(Layout, "far"), effective(db))
    L = db.get(Lead, "l1")
    lead_class.classify_lead(db, L, explain=lambda p, m: "", today=date(2026, 12, 29))
    db.commit()
    return L


def test_the_lead_page_gets_months_and_every_registered_layout(db, client):
    L = sold_out_story(db)
    p = L.class_metrics["pace"]
    assert (p["each"], p["plots"], p["months"], p["early"]) == (2.0, 104, 52, False)
    d = client.get("/api/leads/l1").json()
    row = d["analysis"]["layouts"][0]
    assert (row["registered"], row["sold"], row["per_month"], row["unsure"]) == ("2025-01-06", 24, 2.0, False)
    m = d["analysis"]["monthly"]
    assert m["months"][0] == {"month": "2025-01", "sold": 2, "layouts": 1, "each": 2.0, "ppsf": 2000} and m["months"][-1]["month"] == "2026-11"
    n = client.get("/api/leads/l1/nearby").json()
    assert [(r["name"], r["state"], r["mark"]) for r in n["rows"]] == [("SERASA RETREAT", "new", ""), ("KAILASH NAGAR", "in", "A")] and (n["total"], n["new"]) == (2, 1)
    assert client.get("/api/leads/nope/nearby").status_code == 404


def test_a_lead_without_a_pin_has_no_nearby_list(db, client):
    db.add(Lead(id="l2", contact="919000000002"))
    db.commit()
    assert client.get("/api/leads/l2/nearby").json()["rows"] == []


def test_a_lead_classed_by_hand_keeps_its_class_and_gets_the_new_numbers(db):
    from app.services import lead_class
    L = sold_out_story(db)
    L.lead_class, L.class_by, L.class_reason, L.class_metrics = "bad", "manual", "Bad road", {"rule": "older"}
    db.commit()
    assert lead_class.recheck(db, outdated_only=True) == 0
    assert (L.lead_class, L.class_by, L.class_reason) == ("bad", "manual", "Bad road") and L.class_metrics["pace"]["months"] == 52


def test_both_excels_show_the_months(db, client):
    import io

    import openpyxl
    from app.services import final_excel
    sold_out_story(db)
    cells = lambda ws: [[c.value for c in r] for r in ws.iter_rows()]  # noqa: E731
    for data, lead in ((pipeline.make_workbook("a1"), []), (final_excel.build(), ["1. Area not given"])):
        wb = openpyxl.load_workbook(io.BytesIO(data))
        rows = cells(wb["Sold by month"])
        k = len(lead)
        assert rows[1][: k + 7] == [*lead, "A", "KAILASH NAGAR", 2.6, rows[1][k + 3], 40, 24, 2] and rows[1][k + 3].date() == date(2025, 1, 6)
        assert rows[0].index("Dec-25\nsold") and rows[1][rows[0].index("Dec-25\nsold")] == 2 and not any("INR" in str(h) for h in rows[0])  # EC prices only by quarter
        assert "2.0 plots a month" in rows[2][k + 1]
        land = cells(wb["This land by month"])
        assert "about 52 months" not in land[1][0] and "later than 1 year" in land[1][0] and land[2][k:k + 3] == [1, 2, 2] and land[-1][0] == "... and so on until month 52"
    sheet = client.get("/api/leads/preview").json()
    row = dict(zip([c["label"] for c in sheet["columns"]], sheet["rows"][0]["cells"]))
    assert row["PLOTS FROM THIS LAND"] == 104 and row["MONTHS TO SELL ALL PLOTS"] == 52 and row["PLOTS SOLD PER MONTH BY A NEARBY LAYOUT (AVERAGE)"] == 2
