import io
import time

import openpyxl

from app.db import SessionLocal
from app.models import GeoVillage
from app.services import pipeline
from app.services.ec_parser import parse_ec_rows
from app.services.tnreginet import ECRunResult

from .fixtures import sample_rows

OFFLINE = {"sources.rera": False, "sources.gemini": False, "sources.tngis": False}


def seed_geo():
    with SessionLocal() as db:
        db.add(GeoVillage(zone_id="15", zone="Chengalpattu", district_id="20004", district="Chengalpattu", sro_id="20096:1",
                          sro="Thiruporur", village_id="1", village="Thayur-B", village_norm="thayurb"))
        db.commit()


def wait_for(fn, timeout=40.0, step=0.15):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("timed out waiting for condition")


def make_analysis(client, **extra):
    body = {"name": "Demo", "subject_name": "Subject land", "subject_lat": 12.6, "subject_lon": 80.1, "radius_km": 10,
            "overrides": OFFLINE,
            "layouts": [{"project_name": "Demo Layout", "village": "Thayur", "taluk": "Thiruporur", "district": "Chengalpattu",
                         "survey_numbers": ["996/1A", "2", "1007"]}], **extra}
    r = client.post("/api/analyses", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def status(client, aid):
    return client.get(f"/api/analyses/{aid}").json()["analysis"]["status"]


def test_health_meta_settings(client):
    assert client.get("/api/health").json() == {"ok": True}
    meta = client.get("/api/meta").json()
    assert [s["key"] for s in meta["stages"]][0] == "layouts"
    assert meta["env"]["gemini"] is False  # no secrets are ever returned, only booleans
    s = client.get("/api/settings").json()
    assert any(f["key"] == "ec.start_date" for f in s["schema"])
    r = client.put("/api/settings", json={"ec.concurrency": 99, "excel.start_quarter": "Q1-2015", "bogus": 1}).json()
    assert r["values"]["ec.concurrency"] == 6  # clamped to schema max
    assert r["values"]["excel.start_quarter"] == "Q1-2015" and "bogus" not in r["values"]
    assert client.post("/api/settings/reset").json()["values"]["excel.start_quarter"] == "Q3-2007"


def test_prepare_builds_plan_offline(client):
    seed_geo()
    a = make_analysis(client)
    aid = a["analysis"]["id"]
    assert client.post(f"/api/analyses/{aid}/prepare").status_code == 200
    wait_for(lambda: status(client, aid) == "plan_ready")
    lay = client.get(f"/api/analyses/{aid}").json()["layouts"][0]
    plan = lay["plan"][0]
    assert plan["sro"] == "Thiruporur" and plan["zone"] == "Chengalpattu"
    assert plan["villages"][0]["village"] == "Thayur-B"
    assert plan["villages"][0]["surveys"] == ["996", "1007"]  # sub-division '2' is not a base survey number


def test_full_run_with_captcha_round_trip(client, monkeypatch, tmp_path):
    seed_geo()
    aid = make_analysis(client)["analysis"]["id"]
    client.post(f"/api/analyses/{aid}/prepare")
    wait_for(lambda: status(client, aid) == "plan_ready")

    pdf = tmp_path / "ec.pdf"
    pdf.write_bytes(b"%PDF-fake")

    def fake_search(spec, opts, ask, log, cancelled):
        assert spec.sro == "Thiruporur" and [i["survey"] for i in spec.items] == ["996", "1007"]
        ans = ask(b"\x89PNG-fake", 1)
        assert ans.action == "answer" and ans.text == "AB12"
        return ECRunResult("done", "EC retrieved", pdf_path=str(pdf))

    monkeypatch.setattr(pipeline, "run_ec_search", fake_search)
    monkeypatch.setattr(pipeline, "parse_ec_pdf", lambda _p: parse_ec_rows(sample_rows()))

    assert client.post(f"/api/analyses/{aid}/run").status_code == 200
    cap = wait_for(lambda: (client.get("/api/captchas").json() or [None])[0])
    assert cap["analysis_id"] == aid and "Demo Layout" in cap["label"]
    img = client.get(f"/api/captchas/{cap['id']}/image")
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert client.get(f"/api/analyses/{aid}").json()["pending_captchas"] == 1
    assert client.post(f"/api/captchas/{cap['id']}/solve", json={"text": "AB12"}).status_code == 200
    assert client.post(f"/api/captchas/{cap['id']}/solve", json={"text": "x"}).status_code == 410  # already consumed

    wait_for(lambda: status(client, aid) in ("review", "failed"))
    detail = client.get(f"/api/analyses/{aid}").json()
    assert detail["analysis"]["status"] == "review", detail["analysis"]["error"]
    assert detail["analysis"]["progress"] == 1.0
    lay = detail["layouts"][0]
    assert lay["metrics"]["total_sold"] == 4 and lay["unit_size_range"] == "441 - 1825"
    assert detail["tasks"][0]["status"] == "done" and detail["tasks"][0]["entry_count"] == 7

    entries = client.get(f"/api/analyses/{aid}/entries").json()
    assert len(entries) == 7 and sum(e["is_first_sale"] for e in entries) == 4

    # toggling a sale recomputes the layout and sticks across recomputes
    resale = next(e for e in entries if e["serial"] == 6)
    r = client.patch(f"/api/entries/{resale['id']}", json={"is_first_sale": True}).json()
    assert r["metrics"]["total_sold"] == 5
    client.post(f"/api/analyses/{aid}/recompute")
    assert client.get(f"/api/analyses/{aid}").json()["layouts"][0]["metrics"]["total_sold"] == 5

    # user edits win over derived values
    lid = lay["id"]
    client.patch(f"/api/layouts/{lid}", json={"launch_bsp": 1234, "launched_units": 20})
    client.post(f"/api/analyses/{aid}/recompute")
    lay2 = client.get(f"/api/analyses/{aid}").json()["layouts"][0]
    assert lay2["launch_bsp"] == 1234 and lay2["unsold_units"] == 15 and lay2["absorbed_pct"] == 25.0

    x = client.get(f"/api/analyses/{aid}/export.xlsx")
    assert x.status_code == 200 and "spreadsheetml" in x.headers["content-type"]
    ws = openpyxl.load_workbook(io.BytesIO(x.content)).worksheets[0]
    assert ws["C3"].value == "Demo Layout" and ws["N3"].value == 1234

    log = client.get(f"/api/analyses/{aid}/log").json()
    assert any("CAPTCHA waiting" in e["message"] for e in log)
    assert any(e["level"] == "ok" and "ready" in e["message"].lower() for e in log)


def test_skipped_captcha_marks_task_skipped_and_rerun_retries(client, monkeypatch):
    seed_geo()
    aid = make_analysis(client)["analysis"]["id"]
    client.post(f"/api/analyses/{aid}/prepare")
    wait_for(lambda: status(client, aid) == "plan_ready")

    def fake_search(spec, opts, ask, log, cancelled):
        ans = ask(b"png", 1)
        return ECRunResult("skipped" if ans.action == "skip" else "done", "x")

    monkeypatch.setattr(pipeline, "run_ec_search", fake_search)
    monkeypatch.setattr(pipeline, "parse_ec_pdf", lambda _p: parse_ec_rows(sample_rows()))
    client.post(f"/api/analyses/{aid}/run")
    cap = wait_for(lambda: (client.get("/api/captchas").json() or [None])[0])
    assert client.post(f"/api/captchas/{cap['id']}/skip").status_code == 200
    wait_for(lambda: status(client, aid) in ("plan_ready", "review", "failed"))
    detail = client.get(f"/api/analyses/{aid}").json()
    assert detail["analysis"]["status"] == "plan_ready"  # nothing retrieved -> back to the plan, ready to re-run
    assert detail["tasks"][0]["status"] == "skipped"
    assert client.get("/api/captchas").json() == []


def test_cancel_releases_waiting_captcha(client, monkeypatch):
    seed_geo()
    aid = make_analysis(client)["analysis"]["id"]
    client.post(f"/api/analyses/{aid}/prepare")
    wait_for(lambda: status(client, aid) == "plan_ready")
    monkeypatch.setattr(pipeline, "run_ec_search", lambda spec, opts, ask, log, cancelled: ECRunResult(
        "cancelled" if ask(b"png", 1).action == "cancel" else "done", ""))
    client.post(f"/api/analyses/{aid}/run")
    wait_for(lambda: client.get("/api/captchas").json())
    client.post(f"/api/analyses/{aid}/cancel")
    wait_for(lambda: status(client, aid) == "cancelled")
    assert client.get("/api/captchas").json() == []


def test_event_poller_reports_log_and_state(client):
    from app.routers.analyses import _poll

    aid = make_analysis(client)["analysis"]["id"]
    evs, state = _poll(aid, 0)
    assert any("Analysis created" in e["message"] for e in evs)
    assert state["status"] == "draft" and state["pending_captchas"] == 0
    assert _poll(aid, evs[-1]["id"])[0] == []  # nothing new after the last id


def test_delete_analysis(client):
    from app.config import env

    aid = make_analysis(client)["analysis"]["id"]
    folder = env().data_dir / "ec" / aid
    folder.mkdir(parents=True)
    (folder / "x.pdf").write_bytes(b"%PDF-1.4")
    assert client.delete(f"/api/analyses/{aid}").json() == {"ok": True}
    assert not folder.exists()  # the downloaded EC (personal data) is removed with the analysis
    assert client.get(f"/api/analyses/{aid}").status_code == 404


def test_init_db_adds_missing_columns():
    from sqlalchemy import inspect, text

    from app.db import engine, init_db

    with engine.begin() as c:
        c.execute(text("ALTER TABLE ec_tasks DROP COLUMN signature"))
    assert "signature" not in {col["name"] for col in inspect(engine).get_columns("ec_tasks")}
    init_db()
    assert "signature" in {col["name"] for col in inspect(engine).get_columns("ec_tasks")}


def test_upload_ec_pdf_parses_and_recomputes(client, monkeypatch):
    from app.routers import analyses as analyses_router

    monkeypatch.setattr(analyses_router, "parse_ec_pdf", lambda _data: parse_ec_rows(sample_rows()))
    d = make_analysis(client)
    aid, lid = d["analysis"]["id"], d["layouts"][0]["id"]
    assert client.post(f"/api/layouts/{lid}/ec-upload", files={"file": ("x.txt", b"hello", "text/plain")}).status_code == 400
    r = client.post(f"/api/layouts/{lid}/ec-upload", files={"file": ("ec.pdf", b"%PDF-1.4 fake", "application/pdf")})
    assert r.status_code == 200 and r.json()["entries"] == 7
    detail = client.get(f"/api/analyses/{aid}").json()
    assert detail["layouts"][0]["metrics"]["total_sold"] == 4  # recomputed immediately, no second step needed
    assert detail["analysis"]["status"] == "review" and detail["entries_count"] == 7
    assert detail["analysis"]["progress"] == 1.0  # the bar must agree with the status


def test_web_research_sets_launch_date_and_drives_the_ec_period(client, monkeypatch):
    from datetime import date, timedelta

    from app.config import env
    from app.models import ReraProject
    from app.services import ec_dates, gemini, websearch

    seed_geo()
    with SessionLocal() as db:
        db.add(ReraProject(reg_no="TNRERA/35/LO/0003/2026", reg_date=date(2026, 1, 2), year=2026, promoter="A PADMANABAN, Door 1",
                           project_name="Demo Layout", name_norm="demo layout", plots=48, survey_numbers=["996/1A"], village="Thayur",
                           taluk="Thiruporur", district="Chengalpattu", lat=12.6, lon=80.1, status="Completed"))
        db.commit()
    monkeypatch.setattr(env(), "gemini_api_key", "x")
    monkeypatch.setattr(websearch, "pick_provider", lambda pref="auto": "jina")
    monkeypatch.setattr(websearch, "research", lambda *a, **k: [websearch.Hit("Demo Layout", "https://verified.realestate/demo", "48 plots")])
    src = lambda v: {"value": v, "url": "https://verified.realestate/demo", "title": "t"}  # noqa: E731
    monkeypatch.setattr(gemini, "extract_layout_facts", lambda *a, **k: {
        "launch_date": src("2024-03-01"), "total_plots": src(52), "survey_numbers": src(["996/1A", "1007"]),
        "plottable_area_sqm": src(5849.12), "_conflicts": "page 2 says 50"})
    monkeypatch.setattr(gemini, "lookup_layout", lambda *a, **k: (_ for _ in ()).throw(gemini.GeminiError("quota")))

    body = {"name": "Web demo", "layouts": [{"project_name": "Demo Layout"}],
            "overrides": {"sources.rera": True, "sources.gemini": True, "sources.web_search": True, "sources.tngis": False}}
    d = client.post("/api/analyses", json=body).json()
    aid = d["analysis"]["id"]
    client.post(f"/api/analyses/{aid}/prepare")
    wait_for(lambda: status(client, aid) in ("plan_ready", "failed"))
    lay = client.get(f"/api/analyses/{aid}").json()["layouts"][0]

    assert lay["launch_date"] == "2024-03-01"  # the web date replaced the TNRERA registration-date proxy
    assert lay["provenance"]["launch_date"]["source"] == "web" and "verified.realestate" in lay["provenance"]["launch_date"]["url"]
    assert lay["launched_units"] == 48  # TNRERA is authoritative for plots ...
    assert "Listing sites say 52 plots" in lay["notes"] and "Sources disagree" in lay["notes"]  # ... but the disagreement is recorded
    assert lay["launched_sqft"] == round(5849.12 * 10.7639)  # plottable area converted from square metres
    assert lay["survey_numbers"] == ["996/1A"]  # existing TNRERA survey numbers are not overwritten
    assert lay["ec_window"]["start"] == "01-Mar-2009"  # launch 2024-03-01 minus 15 years

    seen = {}

    def fake_search(spec, opts, ask, log, cancelled):
        seen["spec"] = spec
        return ECRunResult("empty", "no records", start_used="05-Mar-2009", end_used="30-Jul-2025")

    monkeypatch.setattr(pipeline, "run_ec_search", fake_search)
    client.post(f"/api/analyses/{aid}/run")
    wait_for(lambda: status(client, aid) in ("plan_ready", "review", "failed"))
    assert seen["spec"].start_date == "01-Mar-2009"
    assert seen["spec"].end_date == ec_dates.fmt(date.today() - timedelta(days=1))
    task = client.get(f"/api/analyses/{aid}").json()["tasks"][0]
    assert (task["start_date"], task["end_date"]) == ("05-Mar-2009", "30-Jul-2025")  # the period the portal actually accepted


def test_analyse_stage_logs_after_commit_instead_of_deadlocking_on_sqlite(client):
    """Regression: layouts whose stored metrics change (a real write) must not block the 'N plots sold' log lines."""
    import threading
    import time

    from app.db import session_scope
    from app.models import Analysis, Event, Layout
    from app.settings_schema import DEFAULTS

    with session_scope() as db:
        a = Analysis(name="lock check")
        db.add(a)
        db.flush()
        aid = a.id
        for n in ("Alpha Nagar", "Beta Nagar", "Gamma Nagar"):
            db.add(Layout(analysis_id=aid, project_name=n, metrics={}))  # {} -> computed metrics is a real change
    t = time.time()
    pipeline._stage_analyze(aid, dict(DEFAULTS), threading.Event())
    assert time.time() - t < 5  # the bug made this wait ~30 s and then raise "database is locked"
    with session_scope() as db:
        msgs = [e.message for e in db.query(Event).filter_by(analysis_id=aid, stage="analyze").all()]
    assert len(msgs) == 3 and all("plots sold" in m for m in msgs)


def test_subject_land_is_not_web_searched(client, monkeypatch):
    from app.config import env
    from app.services import websearch

    seed_geo()  # otherwise the app would crawl the real portal for its village list
    seen = []
    monkeypatch.setattr(env(), "gemini_api_key", "x")
    monkeypatch.setattr(websearch, "pick_provider", lambda pref="auto": "jina")
    monkeypatch.setattr(websearch, "research", lambda name, *a, **k: seen.append(name) or [])
    body = {"name": "subject check", "overrides": {"sources.rera": False, "sources.gemini": True, "sources.web_search": True, "sources.tngis": False},
            "layouts": [{"project_name": "Real Layout"}, {"project_name": "Plot near Karanai, Thirumazhisai", "role": "subject"}]}
    from app.services import gemini
    monkeypatch.setattr(gemini, "lookup_layout", lambda name, *a, **k: seen.append(f"gemini:{name}") or {})
    aid = client.post("/api/analyses", json=body).json()["analysis"]["id"]
    client.post(f"/api/analyses/{aid}/prepare")
    wait_for(lambda: status(client, aid) in ("plan_ready", "failed"))
    assert "Real Layout" in seen and "gemini:Real Layout" in seen
    assert not any("Plot near Karanai" in x for x in seen)  # neither the web search nor Gemini was asked about the subject land


# ---------------------------------------------------------------- nearby layouts (New analysis form)
def _seed_rera(rows):
    from datetime import date

    from app.db import session_scope
    from app.models import ReraProject

    with session_scope() as db:
        for reg, name, lat, lon, plots, reg_date in rows:
            db.add(ReraProject(reg_no=reg, project_name=name, name_norm=name.lower(), lat=lat, lon=lon, plots=plots,
                               reg_date=date.fromisoformat(reg_date) if reg_date else None, promoter="X Ltd", survey_numbers=[]))


def test_nearby_marks_suggested_layouts_from_the_settings_rules(client):
    from datetime import date

    old, new = "2022-03-01", date.today().isoformat()
    _seed_rera([
        ("R1", "Old big", 12.7500, 80.1800, 50, old),        # suggested
        ("R2", "Brand new", 12.7510, 80.1810, 50, new),      # registered today: it is competition, so it counts
        ("R9", "Before 2020", 12.7505, 80.1805, 50, "2019-06-01"),  # older than the first year: not shown at all
        ("R3", "Old tiny", 12.7520, 80.1820, 3, old),        # too small
        ("R4", "Sector A", 12.7600, 80.1900, 20, old),       # same spot as Sector B...
        ("R5", "Sector B", 12.7600, 80.1900, 90, old),       # ...the bigger one wins
        ("R6", "", 12.7700, 80.1700, 40, old),               # TNRERA has no name for it: still a layout next to the land
        ("R8", "OLD BIG Registration of Layout for House sites with 9 Plots", 12.7800, 80.1500, 30, old),  # same name as R1 once cleaned
        ("R7", "Far away", 13.5000, 80.5000, 40, old),       # outside the radius
    ])
    r = client.get("/api/rera/nearby", params={"lat": 12.75, "lon": 80.18, "radius": 10})
    assert r.status_code == 200
    by = {x["reg_no"]: x["suggested"] for x in r.json()}
    assert "R7" not in by and "R9" not in by
    assert by == {"R1": True, "R2": True, "R3": False, "R4": False, "R5": True, "R6": True, "R8": False}

    # the rules are settings, not code: relaxing them changes the answer
    client.put("/api/settings", json={"nearby.min_plots": 0, "nearby.one_per_location": False, "nearby.max_layouts": 2})
    by = {x["reg_no"]: x["suggested"] for x in client.get("/api/rera/nearby", params={"lat": 12.75, "lon": 80.18, "radius": 10}).json()}
    assert [k for k, v in by.items() if v] == ["R1", "R2"]  # nearest two, capped by max_layouts


def test_manual_layout_with_coordinates_gets_distance_and_the_nearer_same_name_match(client, monkeypatch):
    seed_geo()  # or the test would read the village list from the real portal
    _seed_rera([
        ("N1", "Green Meadows", 12.9000, 80.3000, 30, "2022-01-01"),   # same name, 20+ km away
        ("N2", "Green Meadows", 12.7510, 80.1820, 40, "2022-01-01"),   # same name, right where the user pointed
    ])
    d = client.post("/api/analyses", json={
        "name": "m", "subject_name": "Thayyur", "subject_lat": 12.75, "subject_lon": 80.18, "radius_km": 10,
        "layouts": [{"project_name": "Green Meadows", "lat": 12.7511, "lon": 80.1821, "source": "manual"}]}).json()
    client.put("/api/settings", json={"sources.gemini": False, "sources.web_search": False, "sources.tngis": False})
    assert client.post(f"/api/analyses/{d['analysis']['id']}/prepare").status_code == 200
    import time
    for _ in range(60):
        det = client.get(f"/api/analyses/{d['analysis']['id']}").json()
        if det["analysis"]["status"] not in ("created", "preparing"):
            break
        time.sleep(0.5)
    lay = det["layouts"][0]
    assert lay["rera_no"] == "N2"
    assert lay["distance_km"] is not None and lay["distance_km"] < 1


# ---------------------------------------------------------------- viewing the EC itself
def test_uploaded_ec_is_saved_viewable_and_survives_a_run(client, monkeypatch):
    from app.routers import analyses as analyses_router

    monkeypatch.setattr(analyses_router, "parse_ec_pdf", lambda _data: parse_ec_rows(sample_rows()))
    d = make_analysis(client)
    aid, lid = d["analysis"]["id"], d["layouts"][0]["id"]
    assert all(t["has_pdf"] is False for t in client.get(f"/api/analyses/{aid}").json()["tasks"])  # nothing to view yet

    pdf = b"%PDF-1.4 fake ec body"
    assert client.post(f"/api/layouts/{lid}/ec-upload", files={"file": ("my-ec.pdf", pdf, "application/pdf")}).status_code == 200
    det = client.get(f"/api/analyses/{aid}").json()
    t = [x for x in det["tasks"] if x["layout_id"] == lid][0]
    assert t["has_pdf"] is True and "my-ec.pdf" in t["message"]
    assert "pdf_path" not in t  # server paths never reach the browser

    r = client.get(f"/api/ec-files/{t['id']}")
    assert r.status_code == 200 and r.content == pdf
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline")

    # a later run must not re-parse the upload (that would wipe edits and translated names)
    import threading

    from app.config import env
    from app.db import session_scope
    from app.models import ECEntry
    from app.services import pipeline
    from app.settings_schema import DEFAULTS

    with session_scope() as db:
        db.query(ECEntry).filter_by(analysis_id=aid).first().nature = "EDITED"
    pipeline._stage_parse(aid, DEFAULTS, threading.Event())
    with session_scope() as db:
        assert db.query(ECEntry).filter_by(analysis_id=aid, nature="EDITED").count() == 1

    # deleting the analysis removes the saved EC (it holds personal data)
    pdf_dir = env().data_dir / "ec" / aid
    assert pdf_dir.exists()
    assert client.delete(f"/api/analyses/{aid}").status_code == 200
    assert not pdf_dir.exists()
    assert client.get(f"/api/ec-files/{t['id']}").status_code == 404


def test_ec_file_endpoint_refuses_unknown_tasks_and_paths_outside_the_ec_folder(client, tmp_path):
    from app.db import session_scope
    from app.models import ECTask

    d = make_analysis(client)
    aid, lid = d["analysis"]["id"], d["layouts"][0]["id"]
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4 not yours")
    with session_scope() as db:
        t = ECTask(analysis_id=aid, layout_id=lid, status="done", pdf_path=str(outside))
        db.add(t)
        db.flush()
        tid = t.id
    assert client.get("/api/ec-files/nope").status_code == 404
    assert client.get(f"/api/ec-files/{tid}").status_code == 404  # a PDF elsewhere on disk is never served
    assert [x for x in client.get(f"/api/analyses/{aid}").json()["tasks"] if x["id"] == tid][0]["has_pdf"] is False


def test_gemini_web_search_is_off_by_default(client):
    assert client.get("/api/settings").json()["values"]["sources.gemini_search"] is False


def test_pressing_run_keeps_an_uploaded_ec_and_its_view_link(client, monkeypatch):
    """build_tasks drops searches that are no longer in the plan: it must not drop an uploaded EC."""
    from app.routers import analyses as analyses_router
    from app.settings_schema import DEFAULTS

    monkeypatch.setattr(analyses_router, "parse_ec_pdf", lambda _data: parse_ec_rows(sample_rows()))
    d = make_analysis(client)
    aid, lid = d["analysis"]["id"], d["layouts"][0]["id"]
    assert client.post(f"/api/layouts/{lid}/ec-upload", files={"file": ("my-ec.pdf", b"%PDF-1.4 fake", "application/pdf")}).status_code == 200
    before = [t for t in client.get(f"/api/analyses/{aid}").json()["tasks"] if t["has_pdf"]]
    assert len(before) == 1

    pipeline.build_tasks(aid, DEFAULTS)  # what Run does first

    after = [t for t in client.get(f"/api/analyses/{aid}").json()["tasks"] if t["has_pdf"]]
    assert [t["id"] for t in after] == [before[0]["id"]]
    assert client.get(f"/api/ec-files/{after[0]['id']}").status_code == 200


def test_a_village_that_moved_to_another_office_is_searched_there(client, monkeypatch, tmp_path):
    from app.db import session_scope
    from app.models import ECTask, Layout

    seed_geo()
    aid = make_analysis(client)["analysis"]["id"]
    client.post(f"/api/analyses/{aid}/prepare")
    wait_for(lambda: status(client, aid) == "plan_ready")
    pdf = tmp_path / "ec.pdf"
    pdf.write_bytes(b"%PDF-fake")
    other = lambda sro, district="Chengalpattu", village="Thayur-B": {"village": village, "zone": "Chengalpattu", "district": district, "sro": sro, "score": 0.9, "confidence": 0.9}  # noqa: E731

    def offices(*alternatives):
        with session_scope() as db:
            lay = db.query(Layout).filter_by(analysis_id=aid).one()
            e = dict(lay.plan[0])
            district = e["district"]
            lay.plan = [{**e, "alternatives": [{**a, "district": a["district"] if a["district"] != "Chengalpattu" else district} for a in alternatives]}]

    asked = []

    def fake_search(spec, opts, ask, log, cancelled):
        asked.append((spec.sro, spec.items[0]["village"], spec.start_date))
        if spec.sro == "Thiruporur":
            return ECRunResult("empty", "No portal data for this period: the portal's data for these villages ends 31-Oct-1996")
        return ECRunResult("done", "EC retrieved", pdf_path=str(pdf))
    monkeypatch.setattr(pipeline, "run_ec_search", fake_search)
    monkeypatch.setattr(pipeline, "parse_ec_pdf", lambda _p: parse_ec_rows(sample_rows()))

    offices(other("Newoffice"), other("Secondoffice"))  # two would fit: a person has to choose
    client.post(f"/api/analyses/{aid}/run")
    wait_for(lambda: not pipeline.jobs.running(aid))
    assert [a[0] for a in asked] == ["Thiruporur"]

    with session_scope() as db:
        db.query(ECTask).delete()
    asked.clear()
    offices(other("Newoffice"), other("Faroffice", "Elsewhere"), other("Newoffice", village="Payanur"))
    client.post(f"/api/analyses/{aid}/run")
    wait_for(lambda: status(client, aid) == "review")
    assert [a[:2] for a in asked] == [("Thiruporur", "Thayur-B"), ("Newoffice", "Thayur-B")] and asked[0][2] == asked[1][2]
    d = client.get(f"/api/analyses/{aid}").json()
    assert [(t["sro"], t["status"]) for t in d["tasks"]] == [("Newoffice", "done")] and d["layouts"][0]["metrics"]["total_sold"] == 4
    plan = d["layouts"][0]["plan"][0]
    assert plan["sro"] == "Newoffice" and plan["alternatives"][0]["sro"] == "Thiruporur"
    asked.clear()
    client.post(f"/api/analyses/{aid}/run")
    wait_for(lambda: not pipeline.jobs.running(aid))
    assert asked == []  # running it again uses what is there
