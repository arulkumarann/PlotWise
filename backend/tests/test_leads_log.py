"""The Activity log and live progress: what the reader, media, pin and EC steps write, that secrets never reach it,
that senders are read three at a time without being read twice, and that a message arriving mid-read is not lost."""
import threading
import time
from datetime import datetime, timedelta

import httpx
import pytest

from app.config import env
from app.db import SessionLocal
from app.models import Analysis, Layout, Lead, LeadLog, WaContact, WaMessage
from app.services import lead_ec, lead_extract as X, lead_log, lead_worker, wa_media
from app.services.maplink import Pin
from app.services.media_store import MemoryStore

T0 = datetime(2026, 12, 1, 10, 0)
OFFER = {"sender": {"name": "Test Kumar"}, "offers": [{"evidence": [1], "land_details": "Pallikaranai near test colony", "extent_value": 1.25, "extent_unit": "acre",
                                                        "deal_type": "OR", "price_text": "9 cr per acre", "price_amount": 9, "price_scale": "crore", "price_basis": "per_acre"}]}
NONE = {"sender": {}, "offers": []}


@pytest.fixture()
def db(client):
    X._FAIL.clear()
    X._PAUSE_UNTIL = 0.0
    X._HALT_UNTIL = 0.0
    X.LAST.update(running=False, error="", total=0, done=0, current="")
    with SessionLocal() as s:
        yield s


def msg(db, contact, n=1, text="1.25 acres Pallikaranai", **kw):
    db.add(WaMessage(key=f"{contact}-{n}", contact=contact, direction=kw.pop("direction", "in"), ts=T0 + timedelta(minutes=n), type="text", text=text, extract_status="pending", **kw))
    db.commit()


def no_pin(_t):
    return None, "", ""


def lines(db, kind=None):
    q = db.query(LeadLog).order_by(LeadLog.id)
    return [(r.kind, r.level, r.message) for r in (q.filter_by(kind=kind) if kind else q).all()]


def test_secrets_are_blanked_and_old_lines_are_pruned(db, monkeypatch):
    monkeypatch.setattr(env(), "gemini_api_key", "AIzaSyFAKEKEYFORTESTS1234")
    assert lead_log.safe("call failed: key AIzaSyFAKEKEYFORTESTS1234 rejected") == "call failed: key *** rejected"
    assert lead_log.safe("x" * 500, limit=50) == "x" * 50
    monkeypatch.setattr(lead_log, "KEEP", 5)
    monkeypatch.setattr(lead_log, "_n", 0)
    for i in range(11):
        lead_log.log("system", f"line {i}")
    db.expire_all()
    assert db.query(LeadLog).count() == 11  # pruning only looks every 100 lines
    monkeypatch.setattr(lead_log, "_n", 99)  # the next line is the 100th: pruning runs
    lead_log.log("system", "line 11")
    db.expire_all()
    assert db.query(LeadLog).count() == 5 and db.query(LeadLog).order_by(LeadLog.id.desc()).first().message == "line 11"
    assert db.query(LeadLog).order_by(LeadLog.id).first().message == "line 7"


def test_a_read_writes_progress_and_plain_lines(db):
    db.add(WaContact(wa_id="919000000051", book_name="N S KUMAR"))
    msg(db, "919000000051"), msg(db, "919000000052", text="good morning")

    def ask(prompt, model):
        return OFFER if "Pallikaranai" in prompt else NONE

    stats = X.run(ask=ask, resolver=no_pin)
    assert stats["new"] == 1 and stats["empty"] == 1
    got = lines(db, "read")
    texts = [m for _, _, m in got]
    assert texts[0] == "Reading 2 sender(s) with new messages, 2 at a time"
    assert any("N S KUMAR (…0051): 1 messages -> 1 new lead(s)" in t for t in texts)
    assert any("(…0052)" in t or "…0052:" in t for t in texts) and any("no land offer" in t for t in texts)
    assert texts[-1].startswith("Finished: 2 read, 1 new and 0 updated lead(s), 1 without a land offer, 0 error(s)")
    assert "919000000051" not in " ".join(texts)  # never a whole phone number
    assert (X.LAST["total"], X.LAST["done"], X.LAST["running"]) == (2, 2, False)


def test_a_failure_is_logged_with_its_reason_and_without_the_key(db, monkeypatch):
    monkeypatch.setattr(env(), "gemini_api_key", "AIzaSyFAKEKEYFORTESTS1234")
    msg(db, "919000000053")

    def ask(prompt, model):
        raise RuntimeError("Gemini call failed: 429 RESOURCE_EXHAUSTED key=AIzaSyFAKEKEYFORTESTS1234")

    X.run(ask=ask, resolver=no_pin)
    errs = [m for _, lv, m in lines(db, "read") if lv == "error"]
    assert len(errs) == 1 and "Gemini is being asked too fast" in errs[0] and "AIzaSy" not in errs[0] and "Will retry in 15 min" in errs[0]
    assert "AIzaSy" not in X.LAST["error"]
    assert lines(db, "read")[-1][1] == "warn" and "1 error(s)" in lines(db, "read")[-1][2]


def test_senders_are_read_a_few_at_a_time_and_each_exactly_once(db):
    for i in range(7):
        msg(db, f"91900000010{i}", text=f"land number {i}")
    now_, peak, seen, lock = [0], [0], [], threading.Lock()

    def ask(prompt, model):
        with lock:
            now_[0] += 1
            peak[0] = max(peak[0], now_[0])
            seen.append(prompt)
        time.sleep(0.08)
        with lock:
            now_[0] -= 1
        return OFFER

    stats = X.run(ask=ask, resolver=no_pin)
    assert stats["contacts"] == 7 and len(seen) == 7 and len(set(seen)) == 7
    assert peak[0] == 2  # the default: two at a time
    db.expire_all()
    assert db.query(WaMessage).filter_by(extract_status="pending").count() == 0 and db.query(Lead).count() == 7


def test_a_message_that_arrives_while_gemini_is_busy_stays_for_the_next_read(db):
    msg(db, "919000000061")

    def ask(prompt, model):
        with SessionLocal() as other:  # the webhook saves a new message while the read is waiting on Gemini
            msg(other, "919000000061", n=2, text="still available sir")
        return OFFER

    X.run(ask=ask, resolver=no_pin)
    db.expire_all()
    st = {m.key: m.extract_status for m in db.query(WaMessage).all()}
    assert st == {"919000000061-1": "done", "919000000061-2": "pending"}
    assert X.pending_contacts(db) == ["919000000061"]


def test_the_number_read_at_once_is_a_setting(db):
    from app.settings_schema import save_values

    save_values(db, {"leads.read_parallel": 1})
    for i in range(4):
        msg(db, f"91900000020{i}", text=f"land {i}")
    now_, peak, lock = [0], [0], threading.Lock()

    def ask(prompt, model):
        with lock:
            now_[0] += 1
            peak[0] = max(peak[0], now_[0])
        time.sleep(0.04)
        with lock:
            now_[0] -= 1
        return NONE

    X.run(ask=ask, resolver=no_pin)
    assert peak[0] == 1 and any("1 at a time" in m for _, _, m in lines(db, "read"))


def test_when_gemini_says_slow_down_everyone_pauses_once_and_it_is_logged(db, monkeypatch):
    from app.settings_schema import save_values

    save_values(db, {"leads.read_parallel": 1})
    monkeypatch.setattr(X, "RATE_PAUSE_S", 1.5)
    for i in range(3):
        msg(db, f"91900000030{i}", text=f"land {i}")
    stamps = []

    def ask(prompt, model):
        stamps.append(time.time())
        if len(stamps) == 1:
            raise RuntimeError("Gemini call failed: 429 RESOURCE_EXHAUSTED. Quota exceeded")
        return NONE

    X.run(ask=ask, resolver=no_pin)
    assert len(stamps) == 3 and stamps[1] - stamps[0] >= 1.4  # the next sender waited out the pause instead of hitting the limit again
    got = lines(db, "read")
    assert sum(1 for _, lv, m in got if lv == "warn" and "too fast" in m and "pausing all reading for 1.5 seconds" in m) == 1
    assert sum(1 for _, lv, _m in got if lv == "error") == 1


# ------------------------------------------------------------------ the page's feed and numbers
def test_the_log_endpoint_filters_and_is_newest_first(client):
    lead_log.log("read", "first"), lead_log.log("media", "second", "warn"), lead_log.log("read", "third", "error")
    rows = client.get("/api/leads/log").json()
    assert [r["message"] for r in rows] == ["third", "second", "first"] and rows[0]["level"] == "error" and rows[0]["ts"]
    assert [r["message"] for r in client.get("/api/leads/log", params={"kind": "read"}).json()] == ["third", "first"]
    assert [r["message"] for r in client.get("/api/leads/log", params={"level": "warn"}).json()] == ["second"]
    assert [r["message"] for r in client.get("/api/leads/log", params={"since": rows[1]["id"]}).json()] == ["third"]
    assert len(client.get("/api/leads/log", params={"limit": 2}).json()) == 2


def test_the_summary_shows_progress_and_whether_the_background_reader_is_alive(client):
    s = client.get("/api/leads/summary").json()
    assert {"total", "done", "current", "running"} <= set(s["extract"]) and s["worker"]["enabled"] is False and s["worker"]["alive"] is False
    assert {"started_at", "last_pass_at", "passes", "last_error"} <= set(s["worker"])


def test_the_button_says_so_when_it_is_already_reading_or_has_nothing_to_read(client, monkeypatch):
    monkeypatch.setattr(env(), "gemini_api_key", "AIzaSyFAKEKEYFORTESTS1234")
    assert client.post("/api/leads/extract").json() == {"ok": True, "pending": 0}
    monkeypatch.setitem(X.LAST, "running", True)
    r = client.post("/api/leads/extract")
    assert r.status_code == 409 and "progress bar" in r.json()["detail"]


def test_a_failing_step_is_logged_and_the_loop_goes_on(client, monkeypatch):
    monkeypatch.setattr(env(), "gemini_api_key", "AIzaSyFAKEKEYFORTESTS1234")

    def boom(**_kw):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(X, "run", boom)
    before = lead_worker.STATE["passes"]
    lead_worker.once()
    assert lead_worker.STATE["passes"] == before + 1 and lead_worker.STATE["last_error"] == "Reading new messages: database is locked"
    with SessionLocal() as db:
        assert ("system", "error", "Reading new messages failed: database is locked") in lines(db)


def test_media_pins_and_ec_steps_write_lines(db):
    db.add(WaMessage(key="m1", contact="919000000071", type="image", media_id="MID", media_mime="image/jpeg", media_status="pending", extract_status="skipped"))
    db.commit()
    store = MemoryStore()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"\xff\xd8x", headers={"content-type": "image/jpeg"}) if r.url.path.endswith("/content")
                                                         else httpx.Response(200, json={"mime_type": "image/jpeg", "file_size": 3})))
    env().dualhook_api_key = "dh_test"
    try:
        wa_media.download_pending(client=client, store=store)
    finally:
        env().dualhook_api_key = ""
    assert ("media", "ok", "Media: 1 saved to the bucket, 0 expired, 0 failed, 0 to retry") in lines(db)

    a = Lead(contact="919000000071", mediator_name="Pin Test", mobile="9000000071", pin_url="https://maps.app.goo.gl/x")
    db.add(a), db.commit()
    lead_ec._PIN_TRY.clear()
    lead_ec.resolve_pins(lambda u: (None, u, "Could not open the link (ConnectError)"), now_s=1.0)
    lead_ec.resolve_pins(lambda u: (Pin(12.9, 80.2, "link", True), u, ""), now_s=1.0 + lead_ec.PIN_RETRY_S + 1)
    got = [m for k, _, m in lines(db, "pin")]
    assert got[0].startswith("Land without details (Pin Test): map link could not be read: Could not open the link (ConnectError). Will try again in 20 min")
    assert got[1] == "Land without details (Pin Test): map link opened, pin saved (12.9000, 80.2000)"

    db.add(Analysis(id="a77", name="x", status="review", area_price={"listings": [{"ppsf": 20000, "sqft": s, "total": None, "place": "X", "site": "olx.in", "url": "u"} for s in (1000, 1100, 1200)], "at": "2026-12-27"}))
    db.add(Layout(analysis_id="a77", project_name="N", role="peer", metrics={"ppsf": {"2026-Q3": 20000}, "units": {"2026-Q3": 9}, "last_sale": "2026-11-01", "total_sold": 9}))
    L = db.query(Lead).one()
    L.analysis_id, L.ec_status, L.deal_type, L.ask_per_sqft = "a77", "running", "OR", 2000
    db.commit()
    lead_ec.tick(explain=lambda p, m: "Cheap.")
    assert any(k == "ec" and lv == "ok" and m.startswith("Land without details (Pin Test): EC analysis finished, class Best") for k, lv, m in lines(db))
    L = db.query(Lead).one()
    L.analysis_id, L.ec_status, L.lat, L.lon = "", "queued", 17.59, 78.52
    db.commit()
    assert lead_ec.start_ec(L.id)[0] is False
    assert any(k == "ec" and lv == "warn" and "EC analysis not started: The pin is outside Tamil Nadu" in m for k, lv, m in lines(db))


def test_a_later_message_that_changes_the_price_makes_the_class_be_worked_out_again(db):
    from datetime import date

    from app.services.analytics import qkey, quarter_of

    q = qkey(*quarter_of(date.today()))
    db.add(Analysis(id="a5", name="x", status="review", area_price={"listings": [{"ppsf": 10000, "sqft": s, "total": None, "place": "X", "site": "olx.in", "url": "u"} for s in (1000, 1100, 1200)], "at": "2026-12-27"}))
    db.add(Layout(analysis_id="a5", project_name="N", role="peer", metrics={"ppsf": {q: 10000}, "units": {q: 9}, "total_sold": 9,
                                                                             "last_sale": (date.today() - timedelta(days=20)).isoformat()}))
    msg(db, "919000000401", text="1.25 acres Pallikaranai per ground 60 lakhs")
    first = {"sender": {"name": "K"}, "offers": [{**OFFER["offers"][0], "price_text": "60 lakhs per ground", "price_amount": 60, "price_scale": "lakh", "price_basis": "per_ground"}]}
    X.run(ask=lambda p_, m: first, resolver=no_pin)  # 2,500 per sqft = 25% of 10,000: Good
    L = db.query(Lead).one()
    L.analysis_id, L.ec_status = "a5", "running"
    db.commit()
    lead_ec.tick(explain=lambda p_, m: "")
    db.expire_all()
    L = db.query(Lead).one()
    assert (L.lead_class, L.ec_status) == ("good", "review") and L.classified_at is not None

    msg(db, "919000000401", n=2, text="sorry sir the price is 2 crore per ground")
    second = {"sender": {"name": "K"}, "offers": [{**OFFER["offers"][0], "evidence": [1, 2], "price_text": "2 cr per ground", "price_amount": 2, "price_scale": "crore", "price_basis": "per_ground"}]}
    X.run(ask=lambda p_, m: second, resolver=no_pin)
    db.expire_all()
    L = db.query(Lead).one()
    assert db.query(Lead).count() == 1 and round(L.ask_per_sqft) == 8333 and L.lead_class == "good" and L.classified_at is None  # marked for a new look
    lead_ec.tick(explain=lambda p_, m: "")
    db.expire_all()
    L = db.query(Lead).one()
    assert L.lead_class == "bad" and L.classified_at is not None  # 83% of the nearby plot price

    L.lead_class, L.class_by = "mid", "manual"  # a class you set by hand is never re-opened by a new message
    db.commit()
    msg(db, "919000000401", n=3, text="final price 50 lakhs per ground")
    third = {"sender": {"name": "K"}, "offers": [{**OFFER["offers"][0], "evidence": [1, 2, 3], "price_text": "50 lakhs per ground", "price_amount": 50, "price_scale": "lakh", "price_basis": "per_ground"}]}
    X.run(ask=lambda p_, m: third, resolver=no_pin)
    lead_ec.tick(explain=lambda p_, m: "")
    db.expire_all()
    assert db.query(Lead).one().lead_class == "mid"


def test_the_same_error_again_and_again_stops_the_run_and_tells_you(db):
    from app.settings_schema import save_values

    save_values(db, {"leads.read_parallel": 1})
    for i in range(9):
        msg(db, f"91900000050{i}", text=f"land {i}")
    calls = []

    def ask(prompt, model):
        calls.append(1)
        raise RuntimeError("Gemini call failed: Cannot send a request, as the client has been closed.")

    stats = X.run(ask=ask, resolver=no_pin)
    assert len(calls) == X.SAME_ERROR_STOP == stats["errors"]  # five identical failures, nothing read: it stops, it does not fail all nine
    got = lines(db, "read")
    stop = [m for _, lv, m in got if lv == "error" and m.startswith("Stopped after 5 identical errors in a row")]
    assert len(stop) == 1 and "client has been closed" in stop[0] and "press Read new messages" in stop[0]
    assert db.query(WaMessage).filter_by(extract_status="pending").count() == 9  # nothing was marked read
    assert X.run(ask=ask, resolver=no_pin).get("halted") is True and len(calls) == 5  # the next automatic passes wait
    calls.clear()
    X._FAIL.clear()
    X.run(ask=lambda p_, m: NONE, resolver=no_pin, force=True)  # the button overrides the wait
    assert db.query(WaMessage).filter_by(extract_status="pending").count() == 0


def test_one_success_in_the_middle_means_it_keeps_going(db):
    from app.settings_schema import save_values

    save_values(db, {"leads.read_parallel": 1})
    for i in range(8):
        msg(db, f"91900000060{i}", text=f"land {i}")
    n = []

    def ask(prompt, model):
        n.append(1)
        if len(n) in (3, 4, 5, 6):
            raise RuntimeError("boom")  # four in a row, then it recovers: not five
        return NONE

    stats = X.run(ask=ask, resolver=no_pin)
    assert len(n) == 8 and stats["errors"] == 4 and stats["contacts"] == 4 and "halted" not in stats
