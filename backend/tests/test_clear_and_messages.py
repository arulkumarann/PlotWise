"""Deleting only the EC run or only the website prices of a lead, resetting it, and errors in plain words. Made-up data throughout."""
import threading
import time
from datetime import date

import httpx
import pytest

from app.config import env
from app.db import SessionLocal
from app.models import Analysis, CaptchaRequest, ECEntry, ECTask, Layout, Lead, LeadLog, ReraProject, WaMessage, now
from app.services import gemini, jina_keys, lead_ec, pipeline, plain, websearch
from app.services.websearch import SearchError
from app.settings_schema import save_values

ADS = {"listings": [{"ppsf": p, "sqft": 1000, "total": None, "place": "Testur", "site": "m.com", "url": "u"} for p in (3000, 3200, 3400)], "at": "2026-12-27", "n": 3}


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        yield s


@pytest.fixture()
def full(db):
    """A lead with a finished analysis: one layout with an EC and facts from its registration, websites and a person."""
    db.add(ReraProject(reg_no="TN/1/2025", year=2025, project_name="Lake View", promoter="M/s.TEST BUILDERS", village="Testur", plots=40, reg_date=date(2025, 3, 1)))
    db.add(Analysis(id="a1", name="Lead: x", status="review", stage="export", progress=1.0, subject_lat=12.9, subject_lon=80.1, area_price=ADS))
    src = lambda s, **k: {"source": s, **k}  # noqa: E731
    db.add(Layout(id="l1", analysis_id="a1", project_name="Lake View", role="peer", rera_no="TN/1/2025", village="Testur", launched_units=40, launch_date=date(2025, 6, 1), current_bsp="3100", unit_size_range="600 - 1200",
                  unsold_units=39, absorbed_pct=2.5, survey_numbers=["12"], plan=[{"sro": "T"}], current_status="Sold out", micro_market="typed by hand", notes="Mine\nWeb sources: https://w.com/1",
                  provenance={"launched_units": src("rera"), "launch_date": src("web", url="u"), "current_bsp": src("web", url="u"), "current_status": src("web"), "unit_size_range": src("derived"),
                              "unsold_units": src("derived"), "absorbed_pct": src("derived"), "survey_numbers": src("web"), "micro_market": src("user")}))
    db.flush()
    db.add(ECTask(id="t1", analysis_id="a1", layout_id="l1", status="done", signature="s1", start_date="01-Mar-2025", end_date="01-Dec-2026"))
    db.add(ECTask(id="up", analysis_id="a1", layout_id="l1", status="done", signature="upload-1"))
    db.add(CaptchaRequest(analysis_id="a1", task_id="t1", label="x", status="solved"))
    db.add(ECEntry(analysis_id="a1", layout_id="l1", task_id="t1", serial=1, doc_no="1/2026", reg_date=date(2026, 5, 4), nature="Sale Deed", executants=["Test Builders"], claimants=["Buyer A"],
                   consideration=3000000, area_sqft=1000, plot_nos="5", survey_extent="12", property_type="Plot"))
    db.add(WaMessage(key="m1", contact="919000000061", direction="in", ts=now(), text="2 acres Testur", extract_status="done"))
    db.add(Lead(id="L1", contact="919000000061", mediator_name="Broker", mobile="9000000061", land_extent="2 acres", extent_sqft=87120, place="Testur", price_terms="1 crore per acre", ask_per_sqft=229.57, deal_type="OR",
                lat=12.9, lon=80.1, notes="typed", analysis_id="a1", ec_status="review"))
    db.commit()
    from app.settings_schema import effective
    pipeline.recompute_layout(db, db.get(Layout, "l1"), effective(db))
    db.commit()
    lead_ec.tick(explain=lambda p, m: "")
    folder = env().data_dir / "ec" / "a1"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "x.pdf").write_bytes(b"ec")
    db.expire_all()
    L = db.get(Lead, "L1")
    assert L.lead_class and L.class_metrics["bench"]["market_ppsf"] and db.get(Layout, "l1").metrics
    return folder


def clear(client, what, lid="L1"):
    return client.post(f"/api/leads/{lid}/clear", json={"what": what})


def test_only_the_ec_run_is_deleted(client, db, full):
    r = clear(client, "ec")
    assert r.status_code == 200 and r.json()["message"] == "The EC run is deleted. Website prices are kept"
    db.expire_all()
    assert db.query(ECTask).count() == db.query(ECEntry).count() == db.query(CaptchaRequest).count() == 0 and not full.exists()
    l, a, L = db.get(Layout, "l1"), db.get(Analysis, "a1"), db.get(Lead, "L1")
    assert l.metrics == {} and l.unsold_units is None and l.absorbed_pct is None and l.unit_size_range == ""  # everything worked out from the EC
    assert (l.current_bsp, l.launched_units, l.survey_numbers, l.plan, l.micro_market) == ("3100", 40, ["12"], [{"sro": "T"}], "typed by hand") and a.area_price == ADS
    assert (L.analysis_id, L.ec_status, L.lead_class, L.class_reason) == ("a1", "queued", "", "") and (L.place, L.notes) == ("Testur", "typed")
    lead_ec.tick(explain=lambda p, m: "")
    page = client.get("/api/leads/L1").json()
    assert page["lead"]["ec_status"] == "queued" and page["lead"]["lead_class"] == "" and page["bench"]["web"]["n"] == 4  # the website prices are still on the page
    assert page["analysis"]["layouts"][0]["sold"] is None and client.get("/api/leads/final.xlsx").status_code == 200


def test_only_the_website_prices_are_deleted(client, db, full):
    sold = db.get(Layout, "l1").metrics.get("total_sold")
    assert clear(client, "web").json()["message"] == "The website prices are deleted. The EC run is kept"
    db.expire_all()
    l, a, L = db.get(Layout, "l1"), db.get(Analysis, "a1"), db.get(Lead, "L1")
    assert a.area_price == {} and l.current_bsp == "" and l.launch_date == date(2025, 3, 1) and l.provenance["launch_date"]["source"] == "rera"  # the registration's date is back
    assert l.notes == "Mine" and l.micro_market == "typed by hand" and l.survey_numbers == ["12"]  # its EC was searched with these
    assert db.query(ECTask).count() == 2 and db.query(ECEntry).count() == 1 and full.exists() and l.metrics["total_sold"] == sold
    assert L.ec_status == "review" and L.lead_class == "" and "website prices have not been read yet" in L.class_reason  # worked out again at once


def test_a_reset_lead_is_as_it_came_from_the_chat_and_waits(client, db, full):
    db.get(Lead, "L1").class_by = "manual"
    save_values(db, {"leads.ec_mode": "auto"})
    db.commit()
    assert clear(client, "all").json()["message"] == "The lead is reset. Its details and the chat are kept"
    db.expire_all()
    L = db.get(Lead, "L1")
    assert db.query(Analysis).count() == db.query(Layout).count() == db.query(ECTask).count() == db.query(ECEntry).count() == 0 and not full.exists()
    assert (L.analysis_id, L.ec_status, L.lead_class, L.class_by, L.class_reason, L.class_metrics) == ("", "queued", "", "", "", {})
    assert (L.land_extent, L.place, L.price_terms, L.notes, L.lat) == ("2 acres", "Testur", "1 crore per acre", "typed", 12.9) and db.query(WaMessage).count() == 1
    started = []
    lead_ec.tick(start_job=lambda aid, fn: started.append(aid) or True)
    assert not started and db.query(Analysis).count() == 0  # automatic mode does not start at once what was just deleted
    ok, _ = lead_ec.start_ec("L1", start_job=lambda aid, fn: started.append(aid) or True)
    db.expire_all()
    assert ok is False and "No registered layouts" in db.get(Lead, "L1").ec_note  # it can be started by hand (here: no layout has a location)
    assert any("reset" in x.message for x in db.query(LeadLog).all())


def test_deleting_the_analysis_itself_leaves_no_old_class_behind(client, db, full):
    assert client.delete("/api/analyses/a1").status_code == 200
    save_values(db, {"leads.ec_mode": "auto"})
    started = []
    lead_ec.tick(start_job=lambda aid, fn: started.append(aid) or True)
    db.expire_all()
    L = db.get(Lead, "L1")
    assert (L.analysis_id, L.ec_status, L.lead_class, L.class_metrics) == ("", "queued", "", {}) and not started


def test_what_cannot_be_deleted_is_said(client, db, full):
    assert clear(client, "x").status_code == 400 and clear(client, "ec", "nope").status_code == 404
    gate = threading.Event()
    pipeline.jobs.start("a1", lambda ev: gate.wait(5))
    r = clear(client, "ec")
    gate.set()
    assert r.status_code == 409 and "Stop it" in r.json()["detail"] and db.query(ECTask).count() == 2
    db.add(Lead(id="L2", contact="919000000062"))
    db.commit()
    assert clear(client, "web", "L2").status_code == 400 and "no analysis" in clear(client, "ec", "L2").json()["detail"]
    assert clear(client, "all", "L2").status_code == 200  # nothing to lose: fine


def test_a_lead_can_be_reset_while_its_run_is_going_on(client, db, full, monkeypatch):
    """The run is stopped, and what it still writes afterwards does not stay."""
    at_work, go_on = threading.Event(), threading.Event()

    def fetch(aid, ids, s, cancel):
        at_work.set()
        go_on.wait(5)
        folder = env().data_dir / "ec" / aid
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "late.pdf").write_bytes(b"ec")
        if cancel.is_set():
            raise pipeline.Cancelled()

    monkeypatch.setattr(pipeline, "build_tasks", lambda aid, s: ["t1"])
    monkeypatch.setattr(pipeline, "_stage_fetch", fetch)
    pipeline.jobs.start("a1", lambda ev: pipeline.run_analysis("a1", ev))
    assert at_work.wait(5)
    assert clear(client, "all").status_code == 200
    go_on.set()
    end = time.time() + 5
    while pipeline.jobs.running("a1") and time.time() < end:
        time.sleep(0.02)
    db.expire_all()
    assert not pipeline.jobs.running("a1") and not full.exists() and db.query(Analysis).count() == 0 and db.query(ECEntry).count() == 0
    assert db.get(Lead, "L1").ec_status == "queued"


# ------------------------------------------------------------------ the end of a run
@pytest.mark.parametrize("found,status,note", [
    ([("empty", "No portal data"), ("done", "")], "review", ""),  # the portal answered every search: a result, even with nothing in it
    ([("skipped", "Nobody typed the CAPTCHA in time"), ("skipped", "Nobody typed the CAPTCHA in time"), ("failed", "CAPTCHA rejected 3 times")], "failed", "No EC came in: nobody typed the CAPTCHA in time (2 of 3 searches). Press Retry to search again"),
    ([("empty", ""), ("failed", "TNREGINET did not respond")], "failed", "No EC came in: the portal did not answer. Press Retry to search again")])
def test_a_run_without_any_registration_says_why(db, full, monkeypatch, found, status, note):
    def fetch(aid, ids, s, cancel):
        with SessionLocal() as x:
            x.query(ECEntry).delete(), x.query(ECTask).delete()
            for i, (st, m) in enumerate(found):
                x.add(ECTask(id=f"n{i}", analysis_id=aid, layout_id="l1", status=st, message=m, signature=f"n{i}"))
            x.commit()

    monkeypatch.setattr(pipeline, "build_tasks", lambda aid, s: ["t1"])
    monkeypatch.setattr(pipeline, "_stage_fetch", fetch)
    pipeline.run_analysis("a1", threading.Event())
    lead_ec.tick(explain=lambda p, m: "")
    db.expire_all()
    L = db.get(Lead, "L1")
    assert (L.ec_status, L.ec_note) == (status, note)


# ------------------------------------------------------------------ messages
DAY = ("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your plan and billing details. " + "x" * 400 +
       "', 'details': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'quotaValue': '20'}]}}")


@pytest.mark.parametrize("raw,plainly", [
    (DAY, "Gemini's limit for today is used up (the free plan allows few requests a day; billing on the Gemini key lifts that)"),
    ("429 RESOURCE_EXHAUSTED. Please retry in 34s. GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "Gemini is being asked too fast (try again in a minute)"),
    ("400 INVALID_ARGUMENT. {'message': 'API key not valid. Please pass a valid API key.'}", "the Gemini key is not accepted (put a working key on the server)"),
    ("404 NOT_FOUND. models/x is not found for API version v1beta", "the chosen Gemini model is not available (choose another one in Settings)"),
    ("503 UNAVAILABLE. The model is overloaded.", "Gemini is overloaded right now (try again in a few minutes)"),
    ("[Errno 11001] getaddrinfo failed", "Gemini could not be reached (try again in a few minutes)"),
    ("reply was not valid JSON", "Gemini's answer could not be used (try again)"),
    ("something new", "Gemini did not answer properly (something new)")])
def test_gemini_errors_in_plain_words(raw, plainly):
    assert plain.gemini(raw) == plainly


def test_googles_long_answer_is_read_to_its_end_before_it_is_cut(monkeypatch):
    class Models:
        def generate_content(self, **k):
            raise RuntimeError(DAY)

    monkeypatch.setattr(gemini, "_client", lambda: type("C", (), {"models": Models()})())
    with pytest.raises(gemini.GeminiError) as e:
        gemini._generate("x", "m", search=False, json_mode=True)
    assert "limit for today" in plain.gemini(e.value) and "limit for today" in plain.web(e.value) and "limit for today" in plain.run(e.value) and len(str(e.value)) < 300


def test_why_an_analysis_stopped_in_plain_words():
    from playwright.sync_api import TimeoutError as Slow

    assert plain.run(Slow("Timeout 30000ms exceeded.")) == "The registration portal did not answer in time. Press Retry"
    assert plain.run(SearchError("Jina search failed: HTTP 402 x")).startswith("The Jina credit is used up")
    assert plain.run(plain.PlotWiseError("Our own words")) == "Our own words"
    assert plain.run(KeyError("sro")) == "Something went wrong inside PlotWise (KeyError: 'sro'). Press Retry. If it comes back, pass this text on"


def test_the_leads_page_is_told_when_the_search_account_has_no_credit(client, monkeypatch):
    monkeypatch.setattr(env(), "jina_api_key", "k")
    answer = {"code": 402}
    net = httpx.MockTransport(lambda req: httpx.Response(answer["code"], json={"data": []}))
    with pytest.raises(SearchError):
        websearch.search("jina", "plots", [], 5, net)
    assert client.get("/api/leads/summary").json()["web_error"] == "the Jina credit is used up (add credit, or put a new Jina key on the server)"
    answer["code"] = 503
    with pytest.raises(SearchError):
        websearch.search("jina", "plots", [], 5, net)
    assert "credit" in client.get("/api/leads/summary").json()["web_error"]  # a hiccup says nothing about the account
    answer["code"] = 200
    monkeypatch.setattr(jina_keys, "_last_check", 0.0)  # a minute later
    websearch.search("jina", "plots", [], 5, net)
    assert client.get("/api/leads/summary").json()["web_error"] == ""
