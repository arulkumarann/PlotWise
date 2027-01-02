"""The client's profit rule (Best / Economical / Average / Not feasible), the nearby-price benchmark, and the lead -> EC analysis -> class chain. Nothing here uses the portal or Gemini."""
from datetime import date, datetime

import pytest

from app.db import SessionLocal
from app.models import Analysis, Layout, Lead, ReraProject
from app.services import lead_class as C
from app.services import lead_ec as E
from app.settings_schema import effective, save_values

TODAY = date(2026, 12, 26)


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        yield s


def lay(name, ppsf, units, last_sale="2026-11-15", role="peer", enabled=True, aid="a1"):
    return Layout(analysis_id=aid, project_name=name, role=role, enabled=enabled,
                  metrics={"ppsf": ppsf, "units": units, "last_sale": last_sale, "total_sold": sum(units.values())})


def nearby3():
    """Three layouts selling at about 10,000 / 12,000 / 9,000 per sqft, 12 plots in the last four quarters."""
    return [lay("A", {"2026-Q2": 9000, "2026-Q3": 11000}, {"2026-Q3": 5, "2026-Q4": 3}),
            lay("B", {"2026-Q3": 12000}, {"2026-Q3": 2, "2026-Q4": 1}),
            lay("C", {"2026-Q1": 8000, "2026-Q4": 10000}, {"2026-Q4": 1})]


def S(**over):
    return {**{k: v for k, v in __import__("app.settings_schema", fromlist=["DEFAULTS"]).DEFAULTS.items()}, "gemini.model": "m", **over}


ADVERTS = {"listings": [{"ppsf": p, "sqft": 1000, "total": None, "place": "X", "site": "magicbricks.com", "url": "u"} for p in (9000, 10000, 12000)], "at": "2026-12-27"}


def test_benchmark_takes_the_price_from_websites_and_the_sales_from_the_ecs():
    b = C.benchmark(nearby3(), S(), TODAY, ADVERTS)
    assert (b["market_ppsf"], b["price_source"], b["layouts"], b["units_recent"], b["window_quarters"]) == (10000, "web", 3, 12, 4)


def test_a_layout_that_is_off_or_the_land_itself_does_not_count():
    off = [lay("Off", {"2026-Q3": 1}, {"2026-Q3": 5}, enabled=False), lay("Mine", {"2026-Q3": 1}, {"2026-Q3": 5}, role="subject")]
    b = C.benchmark(nearby3() + off, S(), TODAY, ADVERTS)
    assert b["units_recent"] == 12 and b["layouts"] == 3


def test_the_price_in_an_ec_never_decides_anything():
    """Whatever the deeds say, without website prices there is no price, no profit and no class."""
    lead = {"deal_type": "OR", "ask_per_sqft": 2500}
    b = C.benchmark(nearby3(), S(), TODAY, None)
    r = C.rule(lead, b, S())
    assert b["market_ppsf"] is None and r["cls"] == "" and r["profit"] is None and r["unsure"]
    for deeds in (1, 99999):
        other = [lay("A", {"2026-Q3": deeds}, {"2026-Q3": 12})]
        assert C.benchmark(other, S(), TODAY, ADVERTS)["market_ppsf"] == 10000
    assert not any("EC price" in f or "Registered" in f for f in C.rule(lead, C.benchmark(nearby3(), S(), TODAY, ADVERTS), S())["facts"])


WEB = {"n": 3, "low": 9000, "high": 12000, "sites": ["magicbricks.com"]}
BENCH = {"market_ppsf": 10000, "web": WEB, "units_recent": 12, "window_quarters": 4}


CR = 10_000_000
PER_ACRE = 43560  # sqft


def test_subhams_own_example():
    """2 Cr per acre / 26,000 = 770, + 500 = 1,270, so he must sell at 1,905 for a 50% margin (he rounds up a little)."""
    p = C.profit(2 * CR / PER_ACRE, 1905, S())
    assert (p["land_cost"], p["dev_cost"], p["total_cost"]) == (769, 500, 1269) and p["cls"] == "good" and p["pct"] == 50.1
    assert p["ask_per_acre"] == 2 * CR and p["levels"][0]["sell_at"] == 1904
    assert 26000 * S()["leads.dev_cost"] == 13_000_000  # his development cost for one acre


@pytest.mark.parametrize("sell,cls,name", [(1905, "good", "Best"), (1904, "good", "Best"), (1900, "mid", "Economical"), (1650, "mid", "Economical"),
                                           (1645, "avg", "Average"), (1524, "avg", "Average"), (1520, "bad", "Not feasible"), (900, "bad", "Not feasible")])
def test_subhams_four_levels(sell, cls, name):
    r = C.rule({"deal_type": "OR", "ask_per_sqft": 2 * CR / PER_ACRE}, {**BENCH, "market_ppsf": sell}, S())
    assert r["cls"] == cls and C.LABEL[cls] == name and r["ratio_pct"] is None and r["profit"]["sell"] == sell


def test_the_two_leads_analysed_so_far():
    mohan = C.profit(3.5 * CR / PER_ACRE, 2561, S())
    assert (mohan["land_cost"], mohan["total_cost"], mohan["pct"], mohan["cls"]) == (1346, 1846, 38.7, "mid")
    assert [round(x["max_per_acre"] / CR, 2) for x in mohan["levels"]] == [3.14, 3.82, 4.25]  # what the land is worth at 50 / 30 / 20%
    raju = C.profit(2250, 2871, S())
    assert (raju["total_cost"], raju["pct"], raju["cls"]) == (4270, -32.8, "bad")


def test_the_highest_land_price_gives_exactly_that_profit():
    for x in C.profit(1000, 3000, S())["levels"]:
        again = C.profit(x["max_per_acre"] / PER_ACRE, 3000, S())
        assert again["pct"] == x["profit"] and again["cls"] == x["cls"]
    assert [x["max_per_acre"] for x in C.profit(100, 600, S())["levels"]] == [None, None, None]  # plots sell for less than cost + profit even with free land


def test_every_number_is_a_setting():
    lead = {"deal_type": "OR", "ask_per_sqft": 2 * CR / PER_ACRE}
    at = lambda **o: C.rule(lead, {**BENCH, "market_ppsf": 1905}, S(**{k.replace("__", "."): v for k, v in o.items()}))  # noqa: E731
    assert at()["cls"] == "good"
    assert at(leads__dev_cost=700)["cls"] == "avg" and at(leads__saleable_per_acre=20000)["cls"] == "avg"
    assert at(leads__profit_best=60)["cls"] == "mid" and at(leads__profit_best=60, leads__profit_economical=55)["cls"] == "avg"
    assert at(leads__profit_best=90, leads__profit_economical=80, leads__profit_average=70)["cls"] == "bad"
    low = at(leads__sell_pct=90)
    assert low["profit"]["sell"] == 1714 and low["cls"] == "mid" and any("90% of the nearby plot price" in f for f in low["facts"])


@pytest.mark.parametrize("share,cls", [(50, "good"), (60, "mid"), (80, "bad")])
def test_jv_keeps_the_older_share_rule_and_says_so(share, cls):  # share x 59.7% saleable = 30% / 36% / 48% of the plot price
    r = C.rule({"deal_type": "JV", "landowner_share_pct": share}, BENCH, S())
    assert r["cls"] == cls and r["ratio_pct"] == pytest.approx(share * 26000 / 43560, abs=0.1) and r["profit"] is None
    assert any("no profit rule for JV yet" in f for f in r["facts"]) and "older share rule" in r["summary"]
    assert C.rule({"deal_type": "JV", "landowner_share_pct": 60}, BENCH, S(**{"leads.saleable_per_acre": 21000}))["cls"] == "good"


def test_plots_from_this_land_next_to_plots_sold_nearby():
    b = {**BENCH, "plot_sqft": 1200, "units_recent": 204}
    r = C.rule({"deal_type": "OR", "ask_per_sqft": 2500, "extent_sqft": 2 * PER_ACRE}, b, S())
    assert {k: r["pace"][k] for k in ("plots", "plot_sqft", "sold_nearby", "quarters", "months")} == {"plots": 43, "plot_sqft": 1200, "sold_nearby": 204, "quarters": 4, "months": None}
    assert "about 43 plots" in r["facts"][-1]
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 2500}, b, S())["pace"] is None  # size of the land not known: nothing is guessed
    ls = nearby3()
    ls[0].metrics["sold_sqft"], ls[1].metrics["sold_sqft"] = 8 * 1000, 3 * 1500  # the third layout has no plot sizes
    assert C.benchmark(ls, S(), TODAY)["plot_sqft"] == round(12500 / 11)


def test_what_is_missing_is_said_not_guessed():
    assert "landowner" in C.rule({"deal_type": "JV"}, BENCH, S())["needs"]
    assert "asking price" in C.rule({"deal_type": "OR"}, BENCH, S())["needs"]
    assert not C.rule({"deal_type": "OR"}, {**BENCH, "market_ppsf": None}, S())["unsure"]  # the asking price is missing, not the plot price


def no_price(**web):
    return {**BENCH, "market_ppsf": None, "web": {"n": 0, "at": "2026-12-29", "error": "", **web}}


def test_too_few_website_prices_is_not_sure_and_says_what_the_plots_must_sell_at():
    lead = {"deal_type": "OR", "ask_per_sqft": 803.5}  # land 1,346 + 500 = 1,846 per sqft of plot
    r = C.rule(lead, no_price(n=2), S())
    assert r["cls"] == "" and r["unsure"] and r["profit"] is None and r["needed"]["total_cost"] == 1846
    assert [(x["cls"], x["sell_at"]) for x in r["needed"]["levels"]] == [("avg", 2215), ("mid", 2400), ("good", 2769)]
    assert r["needs"].startswith("Not sure: only 2 website prices found nearby, 3 needed.") and "Rs 2,215 for Average, Rs 2,400 for Economical, Rs 2,769 for Best" in r["needs"]
    for x in r["needed"]["levels"]:  # the price it asks for really gives that class
        assert C.rule(lead, {**BENCH, "market_ppsf": x["sell_at"] + 1}, S())["cls"] == x["cls"] and C.rule(lead, {**BENCH, "market_ppsf": x["sell_at"] - 3}, S())["cls"] != x["cls"]
    careful = C.rule(lead, no_price(), S(**{"leads.sell_pct": 90}))["needed"]["levels"][0]["sell_at"]
    assert C.rule(lead, {**BENCH, "market_ppsf": careful + 1}, S(**{"leads.sell_pct": 90}))["cls"] == "avg"


def test_a_failed_search_is_not_reported_as_no_adverts():
    lead = {"deal_type": "OR", "ask_per_sqft": 100}
    assert "could not be checked" in C.rule(lead, no_price(error="the search account has run out of credit"), S())["needs"]
    assert "not been read yet" in C.rule(lead, no_price(at=None), S())["needs"]
    assert "only 1 website price found" in C.rule(lead, no_price(n=1), S())["needs"]


def test_jv_needs_no_plot_price_because_its_rule_is_the_share():
    r = C.rule({"deal_type": "JV", "landowner_share_pct": 60}, no_price(error="x"), S())
    assert r["cls"] == "mid" and not r["unsure"] and not any("Rs" in f for f in r["facts"])


def test_slow_sales_and_a_narrow_road_each_lower_the_class_one_step():
    slow = {**BENCH, "units_recent": 2}
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 2500}, slow, S())["cls"] == "mid"  # Best -> Economical
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 4000}, slow, S())["cls"] == "avg"  # Economical -> Average
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 4500}, slow, S())["cls"] == "bad"  # Average -> Not feasible
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 9000}, slow, S())["cls"] == "bad"  # stays bad
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 2500}, slow, S(**{"leads.slow_check": False}))["cls"] == "good"
    assert C.rule({"deal_type": "OR", "ask_per_sqft": 2500}, slow, S(**{"leads.slow_min_units": 2}))["cls"] == "good"  # 2 is not below 2
    road = {"deal_type": "OR", "ask_per_sqft": 2500, "road_width": "20 feet road"}
    assert C.rule(road, BENCH, S())["cls"] == "good"  # the road check ships switched off
    assert C.rule(road, BENCH, S(**{"leads.road_check": True}))["cls"] == "mid"
    assert C.rule({**road, "road_width": "40 ft"}, BENCH, S(**{"leads.road_check": True}))["cls"] == "good"
    assert C.rule({**road, "road_width": ""}, BENCH, S(**{"leads.road_check": True}))["cls"] == "good"  # unknown width: no penalty
    both = C.rule(road, slow, S(**{"leads.road_check": True}))
    assert both["cls"] == "avg"  # Best -> Economical (slow) -> Average (narrow)
    assert "Lowered to Economical because only 2 plots sold nearby in 4 quarters. Lowered to Average because the road is only 20 ft" in both["summary"]


# ------------------------------------------------------------------ stored class
def mk_lead(db, **kw):
    base = dict(contact="919000000021", mediator_name="Test", mobile="9000000021", deal_type="OR", ask_per_sqft=2500, land_details="Test Nagar")
    L = Lead(**{**base, **kw})
    db.add(L)
    db.commit()
    return L


def mk_analysis(db, status="review"):
    a = Analysis(id="a1", name="Lead: Test", status=status, subject_lat=12.9, subject_lon=80.2, area_price=ADVERTS)
    db.add(a)
    for l in nearby3():
        db.add(l)
    db.commit()
    return a


def test_classify_lead_stores_class_reason_and_facts(db):
    mk_analysis(db)
    L = mk_lead(db, analysis_id="a1")
    got = C.classify_lead(db, L, explain=lambda p, m: "Cheap against nearby plots.", today=TODAY)
    db.commit()
    assert got == "good" and L.lead_class == "good" and L.class_by == "auto" and L.class_reason == "Cheap against nearby plots."
    assert L.class_metrics["bench"]["market_ppsf"] == 10000 and L.class_metrics["profit"]["pct"] == 113.3 and L.class_metrics["rule"] == C.RULE and L.classified_at


def test_the_reason_falls_back_to_the_rule_text_when_gemini_fails(db):
    mk_analysis(db)
    L = mk_lead(db, analysis_id="a1")

    def boom(p, m):
        raise RuntimeError("down")

    C.classify_lead(db, L, explain=boom, today=TODAY)
    assert L.lead_class == "good" and L.class_reason == "Total cost Rs 4,688 per sqft of plot, plots nearby sell at about Rs 10,000: 113.3% profit."


def test_not_sure_is_shown_as_such_and_becomes_a_class_when_prices_arrive(db):
    a = mk_analysis(db)
    a.area_price = {"error": "the search account has run out of credit"}
    L = mk_lead(db, analysis_id="a1")
    assert C.classify_lead(db, L, explain=lambda p, m: "never asked", today=TODAY) == "" and C.label(L) == "Not sure"
    assert L.class_reason.startswith("Not sure: website prices could not be checked") and "credit" not in L.class_reason  # the reason is for the lead page
    assert L.class_metrics["bench"]["web"]["error"] and L.class_metrics["needed"]["levels"]
    a.area_price = ADVERTS
    assert C.classify_lead(db, L, explain=lambda p, m: "", today=TODAY) == "good" and C.label(L) == "Best" and L.class_metrics["needed"] is None
    assert C.label(mk_lead(db, contact="919000000022")) == "Not classified"  # never analysed


def test_gemini_cannot_change_the_class(db):
    mk_analysis(db)
    L = mk_lead(db, analysis_id="a1")
    C.classify_lead(db, L, explain=lambda p, m: "This is a terrible BAD deal.", today=TODAY)
    assert L.lead_class == "good"


def test_a_hand_set_class_survives_until_forced(db):
    mk_analysis(db)
    L = mk_lead(db, analysis_id="a1", lead_class="bad", class_by="manual")
    assert C.classify_lead(db, L, explain=None, today=TODAY) == "bad" and L.class_by == "manual"
    assert C.classify_lead(db, L, explain=lambda p, m: "x", today=TODAY, force=True) == "good" and L.class_by == "auto"


def test_a_lead_that_cannot_be_decided_stays_grey_and_says_why(db):
    mk_analysis(db)
    L = mk_lead(db, analysis_id="a1", ask_per_sqft=None)
    assert C.classify_lead(db, L, explain=None, today=TODAY) == "" and "asking price" in L.class_reason


# ------------------------------------------------------------------ lead -> analysis
def add_rera(db, n=3, lat=12.9, lon=80.2):
    for i in range(n):
        db.add(ReraProject(reg_no=f"TN/Layout/{i}/2020", reg_date=date(2020, 1, 1), promoter=f"M/s. DEV {i}", project_name=f"TEST LAYOUT {i}",
                           plots=30 + i, survey_numbers=["1/1"], village="Testpuram", taluk="T", district="D",
                           lat=lat + 0.01 * (i + 1), lon=lon))
    db.commit()


class Jobs:
    def __init__(self):
        self.started = []

    def __call__(self, aid, fn):
        self.started.append(aid)
        return True


def test_a_lead_without_a_pin_cannot_start(db):
    L = mk_lead(db)
    assert E.start_ec(L.id, Jobs()) == (False, "Add the pin location first")
    db.expire_all()
    assert db.get(Lead, L.id).ec_status == "no_pin"


def test_starting_needs_the_tnrera_list_and_layouts_in_range(db):
    L = mk_lead(db, lat=12.9, lon=80.2)
    ok, msg = E.start_ec(L.id, Jobs())
    assert not ok and "TNRERA list is not downloaded" in msg
    add_rera(db, lat=20.0)  # all far away
    ok, msg = E.start_ec(L.id, Jobs())
    assert not ok and "No registered layouts within 10 km" in msg


def test_start_makes_an_analysis_around_the_pin_with_nearby_layouts(db):
    add_rera(db)
    L = mk_lead(db, lat=12.9, lon=80.2)
    jobs = Jobs()
    ok, msg = E.start_ec(L.id, jobs)
    assert ok and "3 nearby layouts" in msg and len(jobs.started) == 1
    db.expire_all()
    L = db.get(Lead, L.id)
    a = db.get(Analysis, L.analysis_id)
    assert (a.subject_lat, a.subject_lon, a.status) == (12.9, 80.2, "preparing") and a.name == "Lead: Test Nagar"
    lays = db.query(Layout).filter_by(analysis_id=a.id).order_by(Layout.sort).all()
    assert [l.rera_no for l in lays] == ["TN/Layout/0/2020", "TN/Layout/1/2020", "TN/Layout/2/2020"]  # nearest first
    assert all(l.source == "rera" and l.distance_km and l.provenance["rera_no"]["source"] == "rera" for l in lays)
    assert L.ec_status == "preparing"
    # pressing it again while it works does nothing; after a failure it runs the same analysis again
    assert E.start_ec(L.id, jobs)[0] is False
    L.ec_status = "failed"
    db.commit()
    ok, msg = E.start_ec(L.id, jobs)
    assert ok and "again" in msg and db.query(Analysis).count() == 1


def test_sync_follows_the_analysis_and_classifies_when_it_finishes(db):
    mk_analysis(db, status="running")
    L = mk_lead(db, analysis_id="a1", ec_status="preparing", lat=12.9, lon=80.2)
    assert E.sync_lead(db, L, lambda p, m: "ok") and L.ec_status == "running"
    db.get(Analysis, "a1").status = "review"
    E.sync_lead(db, L, lambda p, m: "Cheap.")
    assert L.ec_status == "review" and L.lead_class in ("good", "") and L.classified_at is not None
    a = db.get(Analysis, "a1")
    a.status, a.error = "failed", "portal down"
    L.classified_at = None
    E.sync_lead(db, L)
    assert L.ec_status == "failed" and L.ec_note == "portal down"
    a.status = "plan_ready"
    E.sync_lead(db, L)
    assert L.ec_status == "failed" and L.ec_note == "No EC came in: nothing was searched. Press Retry to search again"


def test_leads_without_an_analysis_are_queued_or_waiting_for_a_pin(db):
    a = mk_lead(db)
    b = mk_lead(db, lat=12.9, lon=80.2)
    E.tick()
    db.expire_all()
    assert db.get(Lead, a.id).ec_status == "no_pin" and db.get(Lead, b.id).ec_status == "queued"


def test_queue_mode_waits_for_you_and_auto_mode_starts_up_to_the_limit(db):
    add_rera(db)
    ids = [mk_lead(db, lat=12.9, lon=80.2).id for _ in range(3)]
    jobs = Jobs()
    assert E.tick(start_job=jobs)["started"] == 0 and not jobs.started  # default: queue
    save_values(db, {"leads.ec_mode": "auto", "leads.max_parallel_ec": 2})
    assert E.tick(start_job=jobs)["started"] == 2
    db.expire_all()
    states = sorted(db.get(Lead, i).ec_status for i in ids)
    assert states == ["preparing", "preparing", "queued"]
    assert E.tick(start_job=jobs)["started"] == 0  # two are active: the third waits


def test_a_pin_outside_tamil_nadu_is_not_sent_to_the_ec_search(db):
    L = mk_lead(db, lat=17.59, lon=78.52)  # Hyderabad
    ok, msg = E.start_ec(L.id, Jobs())
    assert not ok and msg == E.OUTSIDE
    E.tick()
    db.expire_all()
    assert db.get(Lead, L.id).ec_status == "no_pin" and db.get(Lead, L.id).ec_note == E.OUTSIDE
    assert E.in_tn(12.9, 80.2) and not E.in_tn(None, 80.2) and not E.in_tn(28.6, 77.2)


def test_a_map_link_that_failed_to_open_is_tried_again_later_but_not_every_pass(db):
    from app.services.maplink import Pin

    L = mk_lead(db, pin_url="https://maps.app.goo.gl/abc")
    E._PIN_TRY.clear()
    calls = []

    def resolver(url):
        calls.append(url)
        return (Pin(12.9, 80.2, "link", True), url, "") if len(calls) >= 2 else (None, url, "Could not open the link (ConnectError)")

    assert E.resolve_pins(resolver, now_s=1000.0) == 0 and E.resolve_pins(resolver, now_s=1100.0) == 0 and len(calls) == 1  # too soon
    assert E.resolve_pins(resolver, now_s=1000.0 + E.PIN_RETRY_S + 1) == 1
    db.expire_all()
    got = db.get(Lead, L.id)
    assert (got.lat, got.lon, got.pin_source) == (12.9, 80.2, "link")
    assert E.resolve_pins(resolver, now_s=9e9) == 0 and len(calls) == 2  # nothing left to resolve
    typed = mk_lead(db, pin_url="https://maps.app.goo.gl/zzz", edited=["lat", "lon"])
    assert E.resolve_pins(resolver, now_s=9e9 + 10) == 0 and typed.id not in E._PIN_TRY  # a person's own edit is respected


def test_a_link_that_is_not_a_pin_is_explained_on_the_lead_and_not_retried(db):
    L = mk_lead(db, pin_url="https://share.google/abc123")
    E._PIN_TRY.clear()
    why = "Not a map pin: a Google 'share' or business-page link opens a search result or a website, with no location in it. Ask the sender for the Google Maps location pin"
    calls = []

    def resolver(url):
        calls.append(url)
        return None, url, why

    E.resolve_pins(resolver, now_s=1000.0)
    E.tick()
    db.expire_all()
    got = db.get(Lead, L.id)
    assert got.ec_status == "no_pin" and got.ec_note.startswith(E.NOTE_PIN + "Not a map pin") and "Paste the coordinates" in got.ec_note  # the sync keeps the reason
    assert E.resolve_pins(resolver, now_s=1000.0 + 10 * E.PIN_RETRY_S) == 0 and len(calls) == 1  # never retried: it will never become a pin
    from app.models import LeadLog
    assert any("Paste a pin or coordinates on the lead page" in m.message for m in db.query(LeadLog).filter_by(kind="pin").all())


def test_a_link_that_keeps_failing_is_given_up_on_after_a_few_tries_and_a_pin_added_by_hand_still_works(db):
    L = mk_lead(db, pin_url="https://maps.app.goo.gl/x")
    E._PIN_TRY.clear()
    t = 1000.0
    for i in range(E.PIN_MAX_TRIES + 3):
        E.resolve_pins(lambda u: (None, u, "Could not open the link (ConnectTimeout)"), now_s=t)
        t += E.PIN_RETRY_S + 1
    db.expire_all()
    got = db.get(Lead, L.id)
    assert E._PIN_FAILS[L.id] == E.PIN_MAX_TRIES  # the three extra passes did nothing
    assert "ConnectTimeout" in got.ec_note and got.ec_note.endswith("Paste the coordinates or another map link on the lead page")
    got.lat, got.lon, got.edited = 12.9, 80.2, ["lat", "lon"]
    db.commit()
    E.tick()
    db.expire_all()
    assert db.get(Lead, L.id).ec_status == "queued" and db.get(Lead, L.id).ec_note == ""


def test_a_new_rule_or_number_reclasses_analysed_leads_but_never_one_set_by_hand(db):
    mk_analysis(db)
    old = {"bench": {"market_ppsf": 10000}, "ratio_pct": 40.0, "facts": [], "needs": ""}  # as stored before the profit rule
    kw = dict(analysis_id="a1", ec_status="review", classified_at=C.now(), class_metrics=old)
    a = mk_lead(db, lead_class="mid", class_by="auto", **kw)
    hand = mk_lead(db, contact="919000000022", lead_class="mid", class_by="manual", **kw)
    waiting = mk_lead(db, contact="919000000023", analysis_id="a1", ec_status="running")
    assert C.recheck(db, outdated_only=True) == 1
    assert a.lead_class == "good" and a.class_metrics["profit"]["total_cost"] == 4688
    assert (hand.lead_class, hand.class_by) == ("mid", "manual") and hand.class_metrics["profit"]["total_cost"] == 4688 and waiting.classified_at is None
    assert C.recheck(db, outdated_only=True) == 0 and C.recheck(db) == 1  # already on the new rule; a changed number looks at it again
