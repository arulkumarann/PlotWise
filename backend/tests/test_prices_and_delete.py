"""Website prices as the benchmark, one phase per layout, several lands in one message, deleting leads, and running an analysis again.
Every place, price and number is made up; no network."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.config import env
from app.db import SessionLocal
from app.models import Analysis, ECEntry, ECTask, Layout, Lead, LeadDeleted, ReraProject, WaMessage, now
from app.services import analytics, area_prices as P, gemini, lead_class as C, lead_ec as E, lead_extract as X, pipeline, plain
from app.services.websearch import Hit, SearchError
from app.settings_schema import DEFAULTS, effective

TODAY = date(2026, 12, 27)
PLACES = [{"village": "Illalur", "taluk": "Thiruporur", "district": "Chengalpattu"}]


@pytest.fixture()
def db(client):
    X._FAIL.clear()
    X._PAUSE_UNTIL = X._HALT_UNTIL = 0.0
    with SessionLocal() as s:
        yield s


CREDIT = "the Jina credit is used up (add credit, or put a new Jina key on the server)"
NO_ANSWER = "the websites did not answer (try again in a few minutes)"


def S(**over):
    return {**DEFAULTS, "gemini.model": "m", **over}


def lay(name="A", price=None, prov=None, **kw):
    return Layout(id=name, analysis_id="a1", project_name=name, role="peer", enabled=True, current_bsp=price or "", provenance=prov or {}, **kw)


# ------------------------------------------------------------------ reading adverts
def pages():
    return [Hit("Plots in Illalur", "https://www.magicbricks.com/1", "x"), Hit("Plots", "https://www.nobroker.in/2", "y")]


def ad(**kw):
    return {"page": 1, "place": "Illalur, Thiruporur", "size": 1200, "size_unit": "sqft", "price": 36, "price_scale": "lakh", "per_sqft": None, **kw}


def test_the_price_per_sqft_is_worked_out_in_code_from_total_and_size():
    got = P.clean([ad(), ad(size=100, size_unit="sqyd", price=27, page=2)], pages(), PLACES)
    assert [(x["ppsf"], x["sqft"], x["site"]) for x in got] == [(3000, 1200, "magicbricks.com"), (3000, 900, "nobroker.in")]
    assert got[0]["url"] == "https://www.magicbricks.com/1"


@pytest.mark.parametrize("bad", [
    {"place": "Tambaram"}, {"place": None}, {"page": 9}, {"page": "1"}, {"size": 43560}, {"size": 100}, {"price": None}, {"price": 1}, {"per_sqft": 9000},
])
def test_what_is_not_a_plot_here_is_left_out(bad):  # another place, no such page, a whole acre, a parking slot, no price, a typo, two adverts mixed up
    assert P.clean([ad(**bad)], pages(), PLACES) == []


def test_one_site_cannot_decide_the_price_and_repeats_count_once():
    many = [ad(size=1000 + i) for i in range(20)]
    assert len(P.clean(many, pages(), PLACES)) == P.PER_SITE
    assert len(P.clean([ad(), ad(), ad(page=2)], pages(), PLACES)) == 1
    assert P.clean("nonsense", pages(), PLACES) == [] and P.summarise([])["median"] is None


def test_research_reads_pages_and_finds_the_middle_price():
    seen = []

    def ask(prompt, model):
        seen.append(prompt)
        return [ad(price=24), ad(price=36), ad(price=60, page=2)]

    r = P.research(PLACES, "jina", "m", ask=ask, pages=pages())
    assert (r["median"], r["low"], r["high"], r["n"]) == (3000, 2000, 5000, 3) and r["places"] == ["Illalur"]
    assert "Illalur, Thiruporur" in seen[0] and "[2] Plots" in seen[0]


def test_places_are_the_nearest_villages_each_once():
    ls = [SimpleNamespace(village=v, taluk="T", district="D", distance_km=k) for v, k in (("Kayar", 5.0), ("Venpedu", 0.4), ("VENPEDU", 1.0), ("Illalur", 2.0), ("", 0.1), ("Far", 9.0))]
    assert [p["village"] for p in P.places_near(ls)] == ["Venpedu", "Illalur", "Kayar"]
    parts = [SimpleNamespace(village=v, taluk="T", district="D", distance_km=k) for k, v in enumerate(("Pondur", "Pondur ‘C’", 'Nemili "B" Karanthangal', "Pondur 'A'", "Kayar"))]
    assert [p["village"] for p in P.places_near(parts)] == ["Pondur", 'Nemili "B" Karanthangal', "Kayar"]  # part C of a village is the same place
    assert [p["village"] for p in P.places_near(ls, skip=P.places_near(ls))] == ["Far"]


# ------------------------------------------------------------------ the benchmark
AREA = {"listings": [{"ppsf": p, "sqft": 1000, "total": None, "place": "Illalur", "site": "magicbricks.com", "url": "u"} for p in (2000, 2700, 3400)], "at": "2026-12-27T00:00:00"}


def ec_lay(name, price):
    l = lay(name)
    l.metrics = {"ppsf": {"2026-Q3": price}, "units": {"2026-Q3": 9}, "last_sale": "2026-11-01", "total_sold": 9}
    return l


def test_only_website_prices_set_the_price():
    ls = [ec_lay("A", 1000), ec_lay("B", 1100)]
    b = C.benchmark(ls, S(), TODAY, AREA)
    assert (b["market_ppsf"], b["price_source"], b["web"]["n"]) == (2700, "web", 3) and "ec_ppsf" not in b
    two = {"listings": AREA["listings"][:2]}
    b = C.benchmark(ls, S(), TODAY, two)
    assert (b["market_ppsf"], b["price_source"], b["web"]["n"]) == (None, "", 2)  # two adverts are too few by default
    assert C.benchmark(ls, S(**{"leads.web_min_listings": 2}), TODAY, two)["market_ppsf"] == 2350
    assert C.benchmark([], S(), TODAY, AREA)["market_ppsf"] == 2700 and C.benchmark([], S(), TODAY, None)["market_ppsf"] is None


def test_a_layouts_own_advertised_price_counts_but_not_one_taken_from_its_deeds():
    web = lay("W", "4,500-5,000", {"current_bsp": {"source": "web", "url": "https://www.housing.com/x"}})
    typed, deed = lay("T", "3000", {"current_bsp": {"source": "user"}}), lay("D", "1000", {"current_bsp": {"source": "derived"}})
    w = C.web_price([web, typed, deed], None)
    assert [(x["ppsf"], x["site"]) for x in w["listings"]] == [(3000, "typed by you"), (4750, "housing.com")]


def test_the_facts_say_where_the_price_is_from():
    lead = {"deal_type": "OR", "ask_per_sqft": 2250}
    r = C.rule(lead, C.benchmark([ec_lay("A", 1060)], S(), TODAY, AREA), S())
    assert "Websites ask about Rs 2,700" in r["facts"][0] and "magicbricks.com" in r["facts"][0] and r["profit"]["sell"] == 2700 and r["cls"] == "bad"
    assert "1,060" not in " ".join(r["facts"]) and "read too" not in r["facts"][0]
    r = C.rule(lead, C.benchmark([], S(), TODAY, {**AREA, "wider": [{"village": "Kayar", "km": 6.2}, {"village": "Far", "km": None}]}), S())
    assert "The nearest villages had too few adverts, so Kayar (6.2 km), Far were read too" in r["facts"][0]


def test_missing_ec_data_is_not_read_as_slow_sales():
    lead = {"deal_type": "OR", "ask_per_sqft": 700}
    assert C.rule(lead, C.benchmark([], S(), TODAY, AREA), S())["cls"] == "mid"  # truly no sales: Good is lowered
    r = C.rule(lead, C.benchmark([], S(), TODAY, AREA, unfinished=5), S())
    assert r["cls"] == "good" and any("5 EC search(es) did not finish" in f for f in r["facts"])


# ------------------------------------------------------------------ reading them during an analysis
def test_the_analysis_keeps_the_prices_and_does_not_ask_again_for_a_week(db, monkeypatch):
    db.add(Analysis(id="a1", name="x")), db.add(lay("A", village="Illalur", taluk="Thiruporur", distance_km=1.0)), db.commit()
    calls = []
    monkeypatch.setattr(env(), "jina_api_key", "k"), monkeypatch.setattr(env(), "gemini_api_key", "k")
    monkeypatch.setattr(P, "research", lambda places, provider, model: calls.append(places) or {**P.summarise([dict(x) for x in AREA["listings"]]), "places": ["Illalur"]})
    pipeline.area_research("a1", S()), pipeline.area_research("a1", S())
    db.expire_all()
    assert len(calls) == 1 and db.get(Analysis, "a1").area_price["median"] == 2700

    l = db.get(Layout, "A")
    l.current_bsp, l.launch_bsp = "29,691", 2400.0
    l.provenance = {"current_bsp": {"source": "web", "url": "u"}, "launch_bsp": {"source": "web", "url": "u"}}
    db.get(Analysis, "a1").area_price = {}
    db.commit()
    pipeline.area_research("a1", S())
    db.expire_all()
    l = db.get(Layout, "A")
    assert (l.current_bsp, l.launch_bsp) == ("", 2400.0) and "current_bsp" not in l.provenance  # another project's price is thrown out

    def down(*a):
        raise SearchError("HTTP 402")

    db.get(Analysis, "a1").area_price = {}
    db.commit()
    monkeypatch.setattr(P, "research", down)
    pipeline.area_research("a1", S())  # a failure never stops the analysis
    monkeypatch.setattr(env(), "jina_api_key", "")
    pipeline.area_research("a1", S())
    from app.models import Event
    msgs = [e.message for e in db.query(Event).order_by(Event.id).all()]
    assert "credit is used up" in msgs[-2] and "add JINA_API_KEY" in msgs[-1]
    db.expire_all()
    assert db.get(Analysis, "a1").area_price == {"error": "no search key is set on the server (JINA_API_KEY)"}


# ------------------------------------------------------------------ a search that failed, and villages further out
def test_why_the_websites_could_not_be_read_in_plain_words():
    why = plain.web
    assert why(SearchError('Jina search failed: HTTP 402 {"name":"InsufficientBalanceError"}')) == CREDIT == why(SearchError("Jina Reader failed: HTTP 402 x"))
    assert why(SearchError("Jina search failed: HTTP 401 x")) == "the Jina key is not accepted (put a working Jina key on the server)"
    assert why(SearchError("Jina search failed: HTTP 429 x")) == "too many website searches at once (try again in a few minutes)"
    assert why(SearchError("timed out")) == NO_ANSWER == why(SearchError("Jina search failed: HTTP 503 x")) and why(ValueError("no JSON")) == "the pages could not be read (try again)"
    assert why(gemini.GeminiError("reply was not valid JSON")) == "Gemini's answer could not be used (try again)"


def test_searches_that_partly_failed_are_told_apart_from_nothing_for_sale(monkeypatch):
    def search(provider, q, d, n):
        if "DTCP" in q:
            return []
        raise SearchError("Jina search failed: HTTP 402 x")

    monkeypatch.setattr(P.websearch, "search", search)
    r = P.research(PLACES, "jina", "m", ask=lambda p, m: [])
    assert r["n"] == 0 and r["error"] == CREDIT
    monkeypatch.setattr(P.websearch, "search", lambda *a: [])
    assert "error" not in P.research(PLACES, "jina", "m", ask=lambda p, m: [])  # searched properly: nothing is for sale
    monkeypatch.setattr(P.websearch, "search", lambda *a: [Hit("Plots", "https://www.nobroker.in/2", "y")])
    monkeypatch.setattr(P.websearch, "read_jina", lambda url: (_ for _ in ()).throw(SearchError("Jina Reader failed: HTTP 402 x")))
    assert P.research(PLACES, "jina", "m", ask=lambda p, m: [])["error"] == CREDIT


def one_ad(p, place="Illalur"):
    return {"ppsf": p, "sqft": 1000, "total": None, "place": place, "site": "olx.in", "url": "u"}


def wide_land(db):
    """One layout in the analysis, and registered layouts in five villages around it: the last one is beyond 10 km."""
    db.add(Analysis(id="a1", name="x", subject_lat=12.9, subject_lon=80.2, status="review"))
    db.add(lay("A", village="Illalur", taluk="T", distance_km=1.0))
    for i, (v, dlat) in enumerate((("ILLALUR", 0.009), ("Kayar", 0.03), ("Venbedu", 0.045), ("Mambakkam", 0.06), ("Kelambakkam", 0.07), ("Faraway", 0.12))):
        db.add(ReraProject(reg_no=f"R{i}", reg_date=date(2022, 1, 1), year=2022, project_name=f"P{i}", plots=20, village=v, taluk="T", district="D", lat=12.9 + dlat, lon=80.2))
    db.commit()


def test_too_few_adverts_nearby_reads_the_next_three_villages(db, monkeypatch):
    wide_land(db)
    monkeypatch.setattr(env(), "jina_api_key", "k"), monkeypatch.setattr(env(), "gemini_api_key", "k")
    calls = []

    def research(places, provider, model):
        calls.append([p["village"] for p in places])
        ads = [one_ad(2000)] if len(calls) == 1 else [one_ad(2000), one_ad(2600, "Kayar"), one_ad(3000, "Venbedu")]
        return {**P.summarise(ads), "places": calls[-1]}

    monkeypatch.setattr(P, "research", research)
    pipeline.area_research("a1", S(), fresh=True)
    db.expire_all()
    got = db.get(Analysis, "a1").area_price
    assert calls == [["Illalur"], ["Kayar", "Venbedu", "Mambakkam"]]
    assert (got["n"], got["median"]) == (3, 2600) and got["places"] == ["Illalur", "Kayar", "Venbedu", "Mambakkam"]  # the same advert counts once
    assert [(w["village"], round(w["km"])) for w in got["wider"]] == [("Kayar", 3), ("Venbedu", 5), ("Mambakkam", 7)]
    calls.clear()
    monkeypatch.setattr(P, "research", lambda places, *a: calls.append(1) or {**P.summarise([one_ad(x) for x in (2000, 2100, 2200)]), "places": ["Illalur"]})
    pipeline.area_research("a1", S(), fresh=True)
    db.expire_all()
    assert calls == [1] and "wider" not in db.get(Analysis, "a1").area_price  # enough nearby: nothing further is read


def test_a_failure_is_kept_on_the_analysis_and_cleared_by_the_next_good_search(db, monkeypatch):
    wide_land(db)
    monkeypatch.setattr(env(), "jina_api_key", "k"), monkeypatch.setattr(env(), "gemini_api_key", "k")
    good = lambda places, *a: {**P.summarise([dict(x) for x in AREA["listings"]]), "places": ["Illalur"]}  # noqa: E731

    def down(*a):
        raise SearchError("Jina search failed: HTTP 402 x")

    def state():
        db.expire_all()
        x = db.get(Analysis, "a1").area_price
        return x.get("n"), x.get("error")

    monkeypatch.setattr(P, "research", down)
    pipeline.area_research("a1", S())
    assert state() == (None, CREDIT)
    monkeypatch.setattr(P, "research", good)
    pipeline.area_research("a1", S())
    assert state() == (3, None)
    monkeypatch.setattr(P, "research", down)
    pipeline.area_research("a1", S(), fresh=True)
    assert state() == (3, CREDIT)  # prices read before stay, with the warning
    monkeypatch.setattr(P, "research", good)
    pipeline.area_research("a1", S())  # not reused: the last search had failed
    assert state() == (3, None)
    pipeline.area_research("a1", S(), fresh=True, missed=[NO_ANSWER])  # only a layout's own search failed
    assert state() == (3, NO_ANSWER)
    n = {"i": 0}

    def half(places, *a):
        n["i"] += 1
        return {**P.summarise([one_ad(2000)]), "places": ["Illalur"]} if n["i"] == 1 else down()

    monkeypatch.setattr(P, "research", half)
    pipeline.area_research("a1", S(), fresh=True)
    assert state() == (1, CREDIT)  # the nearest villages worked, the further ones did not


# ------------------------------------------------------------------ phases that share a survey number
def test_a_deed_of_another_phase_is_not_a_sale_of_this_one():
    assert [analytics.phase_of(x) for x in ("CASTLE CITY NEW EXTENSION, PHASE IX", "castle phase vi", "Phase-2", "PHASE XI", "Park Square", "Thottam - II")] == [9, 6, 2, 11, None, None]
    def deed(i, name, ticked=False):
        return SimpleNamespace(layout_name=name, is_first_sale=ticked, overridden=ticked, nature="Sale deed", property_type="Plot", consideration=5e5, market_value=None,
                               reg_date=date(2026, 1, i), serial=i, executants=["Castle Homes"], claimants=[f"Buyer {i}"], plot_nos=[str(i)], survey_extent="", area_sqft=1000)
    es = [deed(1, "CASTLE PHASE VII"), deed(2, "CASTLE EXTENSON PHASE VI"), deed(3, ""), deed(4, "CASTLE PHASE V", True)]
    info = analytics.classify_first_sales(es, S(), "CASTLE NEW EXTENSION PHASE VII")
    assert info["other_layout"] == 1 and [e.is_first_sale for e in es] == [True, False, True, True]  # an unnamed deed by the same seller stays, and so does one a person ticked


# ------------------------------------------------------------------ several lands in one message
def offer(place, acres, **kw):
    return {"evidence": [1], "land_details": place, "extent_value": acres, "extent_unit": "acre", "deal_type": "OR", "price_text": "1 cr per acre", "price_amount": 1, "price_scale": "crore", "price_basis": "per_acre", **kw}


def msg(db, n=1, text="1.25 acres land", **kw):
    m = WaMessage(key=f"k{n}", contact="919000000091", direction="in", ts=datetime(2026, 12, 1, 10, n), type="text", text=text, extract_status="pending", **kw)
    db.add(m), db.commit()
    return m


def read(*offers):
    return X.run(ask=lambda p, m: {"sender": {"name": "K"}, "offers": list(offers)}, resolver=lambda t: (None, "", ""), force=True)


def test_every_land_in_one_message_becomes_its_own_lead(db):
    msg(db)
    three = offer("Kelambakkam main road", 2), offer("Kelambakkam lake side", 2), offer("Siruseri", 5)
    read(*three)
    assert sorted(l.land_details for l in db.query(Lead).all()) == ["Kelambakkam lake side", "Kelambakkam main road", "Siruseri"]
    msg(db, 2, "all available")
    read(*[{**o, "evidence": [1, 2]} for o in three])  # reading the chat again finds the same three, not six
    db.expire_all()
    assert db.query(Lead).count() == 3 and {l.extent_sqft for l in db.query(Lead).all()} == {87120.0, 217800.0}


# ------------------------------------------------------------------ deleting
def test_a_deleted_lead_stays_gone_until_the_land_is_offered_again(client, db):
    msg(db)
    read(offer("Siruseri", 5), offer("Navalur", 1))
    ids = {l.land_details: l.id for l in db.query(Lead).all()}
    assert client.delete(f"/api/leads/{ids['Siruseri']}").json() == {"deleted": 1, "analyses": 0}
    assert client.get(f"/api/leads/{ids['Siruseri']}").status_code == 404 and client.delete("/api/leads/nope").status_code == 404
    db.expire_all()
    db.get(WaMessage, db.query(WaMessage).one().id).extract_status = "pending"
    db.commit()
    read(offer("Siruseri", 5), offer("Navalur", 1))
    assert [l.land_details for l in db.query(Lead).all()] == ["Navalur"]  # the old message does not bring it back
    msg(db, 2, "Siruseri 5 acres still available", created_at=now() + timedelta(seconds=5))
    read(offer("Siruseri", 5, evidence=[2]), offer("Navalur", 1))
    assert sorted(l.land_details for l in db.query(Lead).all()) == ["Navalur", "Siruseri"]  # a new message does
    assert db.query(WaMessage).count() == 2  # the chat is never touched


def test_deleting_many_keeps_or_removes_their_analyses_as_asked(client, db, tmp_path):
    for i in (1, 2, 3):
        db.add(Analysis(id=f"a{i}", name="x")), db.add(Layout(analysis_id=f"a{i}", project_name="P")), db.add(ECEntry(analysis_id=f"a{i}", layout_id="l"))
        db.add(Lead(id=f"L{i}", contact="91900000009%d" % i, analysis_id=f"a{i}"))
    db.add(Lead(id="L4", contact="919000000099", analysis_id="a3"))
    db.commit()
    assert client.post("/api/leads/delete", json={"ids": ["L1"]}).json() == {"deleted": 1, "analyses": 0}
    assert client.post("/api/leads/delete", json={"ids": ["L2", "L3", "nope"], "with_analysis": True}).json() == {"deleted": 2, "analyses": 1}
    db.expire_all()
    assert {a.id for a in db.query(Analysis).all()} == {"a1", "a3"}  # a1 was kept; a3 still belongs to another lead
    assert db.query(ECEntry).filter_by(analysis_id="a2").count() == 0 and db.query(LeadDeleted).count() == 3
    assert client.post("/api/leads/delete", json={"ids": []}).json() == {"deleted": 0, "analyses": 0}


# ------------------------------------------------------------------ running again
def test_retry_keeps_finished_searches_and_start_over_drops_them(client, db, monkeypatch):
    db.add(Analysis(id="a1", name="x", status="review", subject_lat=12.9, subject_lon=80.2)), db.add(lay("A")), db.commit()
    db.add(ECTask(id="t1", analysis_id="a1", layout_id="A", status="done", signature="s1")), db.add(ECTask(id="t2", analysis_id="a1", layout_id="A", status="failed", signature="s2"))
    db.add(Lead(id="L1", contact="919000000091", analysis_id="a1", ec_status="review", lat=12.9, lon=80.2)), db.commit()
    assert client.get("/api/leads").json()[0]["unfinished_searches"] == 1 and client.get("/api/leads/L1").json()["lead"]["unfinished_searches"] == 1
    started = []
    monkeypatch.setattr(pipeline.jobs, "start", lambda aid, fn: started.append(aid) or True)
    assert client.post("/api/leads/L1/ec").status_code == 200
    db.expire_all()
    assert db.query(ECTask).count() == 2 and started == ["a1"]
    db.get(Lead, "L1").ec_status = "review"
    db.commit()
    assert client.post("/api/leads/L1/ec?fresh=true").status_code == 200
    db.expire_all()
    assert db.query(ECTask).count() == 0 and db.query(Analysis).count() == 1


def test_a_layout_without_an_ec_is_not_reported_as_unsold(db):
    db.add(Analysis(id="a1", name="x")), db.add(lay("A", launched_units=29)), db.commit()
    db.add(ECTask(id="t1", analysis_id="a1", layout_id="A", status="failed", signature="s")), db.commit()
    l = db.get(Layout, "A")
    l.unsold_units, l.absorbed_pct, l.provenance = 29, 0.0, {"unsold_units": {"source": "derived"}, "absorbed_pct": {"source": "derived"}}
    m = pipeline.recompute_layout(db, l, effective(db))
    assert m["no_data"] is True and l.unsold_units is None and l.absorbed_pct is None  # unknown, not "0% sold"
    db.get(ECTask, "t1").status = "empty"
    db.flush()
    assert pipeline.recompute_layout(db, l, effective(db))["no_data"] is False and (l.unsold_units, l.absorbed_pct) == (29, 0.0)  # searched, truly nothing


# ------------------------------------------------------------------ the price of one development, from websites first
def pr(v, kind="asking", page=1, **kw):
    return {"page": page, "kind": kind, "per_sqft": v, "price": None, "size": None, **kw}


def dev(name, rows, **kw):
    P._dev_cache.clear()
    return P.development_prices(name, "Kattur", "Thiruporur", "Dev", "jina", "m", ask=lambda p, m: rows, pages=pages(), **kw)


def test_a_developments_price_is_the_usual_range_of_its_adverts_without_the_odd_ones():
    r = dev("CAPITAL CITY", [pr(2450), pr(2450), pr(2500, page=2), pr(31500), pr(None, price=30, price_scale="lakh", size=1200, size_unit="sqft"), pr(2200, "launch"), {"page": 7}, "x"])
    assert r["asking"]["text"] == "2450-2500" and r["asking"]["n"] == 3 and r["asking"]["sites"] == ["magicbricks.com", "nobroker.in"]  # 31,500 is a typo; the 2,500 per sqft total repeats
    assert r["launch"]["mid"] == 2200 and dev("X CITY", [])["asking"] is None
    assert dev("Y CITY", [pr(800), pr(9000)])["asking"] is None  # two figures that contradict each other prove nothing
    many = dev("Z CITY", [pr(v) for v in (1500, 1600, 1700, 1800, 1900, 2000, 2100, 2200)])["asking"]
    assert many["text"] == "1700-2000"  # with many adverts, the middle half


def test_phases_asked_for_together_share_one_lookup(monkeypatch):
    import concurrent.futures as cf
    import time

    P._dev_cache.clear()
    calls = []
    monkeypatch.setattr(P, "_dev_pages", lambda *a: calls.append(1) or time.sleep(0.05) or pages())
    names = ["CASTLE GROVE PHASE VII", "CASTLE GROVE NEW EXTENSION, PHASE IX", "CASTLE GROVE PHASE 2"]
    for refresh in (False, True):
        calls.clear()
        fresh = time.time() if refresh else 0.0
        with cf.ThreadPoolExecutor(3) as ex:
            got = list(ex.map(lambda n: P.development_prices(n, "Venbedu", "T", "", "jina", "m", fresh=fresh, ask=lambda p, m: [pr(3000)]), names))
        assert len(calls) == 1 and [g["asking"]["text"] for g in got] == ["3000"] * 3


def test_website_prices_replace_what_the_deeds_suggest_and_a_refresh_needs_no_captcha(client, db, monkeypatch):
    from app.services import gemini, websearch

    db.add(Analysis(id="a1", name="x", status="review")), db.commit()
    db.add(lay("CASTLE GROVE PHASE VII", "1000-1100", {"current_bsp": {"source": "derived"}, "launch_bsp": {"source": "derived"}, "unit_size_range": {"source": "derived"}},
               village="Venbedu", taluk="T", launch_bsp=1000.0, unit_size_range="120 - 1440"))
    db.add(lay("TYPED", "7777", {"current_bsp": {"source": "user"}}, village="Venbedu"))
    db.add(Lead(id="L1", contact="919000000091", analysis_id="a1", ec_status="review", lead_class="bad", class_by="auto", classified_at=now(), deal_type="OR", ask_per_sqft=700))
    db.commit()
    assert client.post("/api/analyses/a1/websites").status_code == 400  # says that the Jina key is missing
    monkeypatch.setattr(env(), "jina_api_key", "k"), monkeypatch.setattr(env(), "gemini_api_key", "k")
    monkeypatch.setattr(websearch, "research", lambda *a, **k: [Hit("t", "https://w.com/1", "s")])
    monkeypatch.setattr(gemini, "extract_layout_facts", lambda *a, **k: {"unit_size_range": {"value": "600 sq.ft - 2,400 Sq. Ft", "url": "https://w.com/1", "title": ""}})
    monkeypatch.setattr(P, "development_prices", lambda *a, **k: {"asking": {"text": "2900-3500", "mid": 3200, "url": "https://m.com/9"}, "launch": None, "pages": 3})
    monkeypatch.setattr(P, "research", lambda *a: {**P.summarise([dict(x) for x in AREA["listings"]]), "places": ["Venbedu"]})
    import threading
    pipeline.refresh_websites("a1", threading.Event())
    db.expire_all()
    l = db.get(Layout, "CASTLE GROVE PHASE VII")
    assert (l.current_bsp, l.unit_size_range, l.provenance["current_bsp"]["source"], l.provenance["current_bsp"]["url"]) == ("2900-3500", "600 - 2400", "web", "https://m.com/9")
    assert l.launch_bsp is None and "launch_bsp" not in l.provenance  # no website had it: a price from the EC is not used instead
    assert db.get(Layout, "TYPED").current_bsp == "7777"  # what you typed is never replaced
    assert db.get(Lead, "L1").classified_at is None and db.query(ECTask).count() == 0
    E.tick(explain=lambda p, m: "")
    db.expire_all()
    assert db.get(Lead, "L1").classified_at is not None and db.get(Lead, "L1").class_metrics["bench"]["price_source"] == "web"


def test_three_phases_with_one_price_count_once():
    ls = [lay(f"CASTLE GROVE PHASE {x}", "3000", {"current_bsp": {"source": "web", "url": "https://m.com"}}) for x in ("VII", "VIII", "IX")]
    assert C.web_price(ls + [lay("OTHER TOWN", "2000", {"current_bsp": {"source": "web", "url": "https://m.com"}})], None)["n"] == 2
