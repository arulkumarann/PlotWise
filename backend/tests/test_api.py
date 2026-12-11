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
    aid = make_analysis(client)["analysis"]["id"]
    assert client.delete(f"/api/analyses/{aid}").json() == {"ok": True}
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
