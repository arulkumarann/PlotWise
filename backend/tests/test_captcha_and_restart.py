"""A CAPTCHA that waited too long gets a new picture, what the portal says is turned into plain results, a restart of the server does not
end an EC run, and the periods that are missing from an EC are named."""
import contextlib
import threading
import time
from datetime import date, datetime

import pytest

from app.db import SessionLocal
from app.models import Analysis, CaptchaRequest, ECEntry, ECTask, Layout, now
from app.services import captcha as C
from app.services import ec_gaps as G
from app.services import pipeline as P
from app.services import tnreginet as T
from app.services.tnreginet import CaptchaAnswer, ECRunOptions, ECRunResult, ECRunSpec
from app.settings_schema import DEFAULTS


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        s.add(Analysis(id="a1", name="x"))
        s.add(Layout(id="l1", analysis_id="a1", project_name="Castle", survey_numbers=["1/6"], launch_date=date(2024, 12, 20),
                     plan=[{"zone": "Z", "district": "D", "sro": "Thiruporur", "villages": [{"village": "Venpedu", "surveys": ["1"]}]}]))
        s.commit()
        yield s


def wait_for(fn, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


# ------------------------------------------------------------------ the queue
def ask_in_background(fn):
    out = {}
    t = threading.Thread(target=lambda: out.update(ans=fn()), daemon=True)
    t.start()
    return t, out


def test_an_old_picture_is_replaced_and_an_answer_for_it_is_refused(client, db):
    t, out = ask_in_background(lambda: C.broker.request("a1", "t", "L", b"png", 1, lambda: False, 60, renew_s=0.5))
    cid = wait_for(lambda: next(iter(C.broker.pending_ids()), None))
    t.join(5)
    assert out["ans"].action == "renew" and not C.broker.pending_ids()
    r = client.post(f"/api/captchas/{cid}/solve", json={"text": "abc"})
    assert r.status_code == 410 and "new one is on its way" in r.json()["detail"]
    t, out = ask_in_background(lambda: C.broker.ask_again("a1", "t", "L", b"png2", 1, lambda: False, 60, renew_s=30))
    cid2 = wait_for(lambda: next(iter(C.broker.pending_ids()), None))
    assert cid2 != cid and client.post(f"/api/captchas/{cid2}/solve", json={"text": "abc"}).status_code == 200
    t.join(5)
    assert out["ans"] == CaptchaAnswer("answer", "abc")


def test_someone_who_just_opened_the_picture_gets_time_to_type_it(client, db):
    t, out = ask_in_background(lambda: C.broker.request("a1", "t", "L", b"png", 1, lambda: False, 60, renew_s=0.5))
    cid = wait_for(lambda: next(iter(C.broker.pending_ids()), None))
    assert client.get(f"/api/captchas/{cid}/image").status_code == 200
    time.sleep(2.2)
    assert C.broker.pending_ids() == {cid}  # still the same picture
    client.post(f"/api/captchas/{cid}/solve", json={"text": "x1"})
    t.join(5)
    assert out["ans"].text == "x1"


def test_a_captcha_nobody_types_ends_as_late_not_as_skipped(db):
    assert C.broker.request("a1", "t", "L", b"png", 1, lambda: False, 0.2).action == "late"
    assert C.broker.request("a1", "t", "L", b"png", 1, lambda: True, 30).action == "cancel"


# ------------------------------------------------------------------ one search, with a pretend portal
class Ctx:
    pages: list = []

    def clear_cookies(self):
        Ctx.cleared = getattr(Ctx, "cleared", 0) + 1


class Page:
    def set_default_timeout(self, *_): ...
    def on(self, *_): ...
    def fill(self, *_): ...
    def click(self, *_): ...


@pytest.fixture()
def search(monkeypatch, tmp_path):
    """search(answers, outcomes, villages) -> (result, pictures shown with their attempt, how often the form was opened)"""
    def go(answers, outcomes=(), villages=("V",), broken_opens=(), said="", retries=3):
        opened, shown, answers, outcomes = [], [], iter(answers), iter(outcomes)
        page, ctx = Page(), Ctx()
        ctx.pages = [page]

        @contextlib.contextmanager
        def session(**_):
            yield None, ctx, page

        def open_form(*_a, **_k):
            opened.append(1)
            if len(opened) in broken_opens:
                raise T.PortalError("TNREGINET did not respond")

        def ask(png, attempt):
            shown.append((png, attempt))
            a = next(answers)
            return a if isinstance(a, CaptchaAnswer) else CaptchaAnswer(a, "abc" if a == "answer" else "")

        def outcome(_p, _c, _t, _x, _d, _log, seen):
            if said:
                seen.append(said)
            return next(outcomes), page

        monkeypatch.setattr(T, "browser_session", session)
        monkeypatch.setattr(T, "open_ec_form", open_form)
        monkeypatch.setattr(T, "fill_form", lambda *_a: (date(2010, 1, 1), date(2026, 1, 1), []))
        monkeypatch.setattr(T, "verify_form_ready", lambda *_: None)
        monkeypatch.setattr(T, "captcha_png", lambda *_: f"picture {len(opened)}".encode())
        monkeypatch.setattr(T, "_clear_stale_messages", lambda *_: None)
        monkeypatch.setattr(T, "refresh_captcha", lambda *_: None)
        monkeypatch.setattr(T, "_wait_outcome", outcome)
        monkeypatch.setattr(T, "_debug_dump", lambda *_: [])
        spec = ECRunSpec("Z", "D", "S", [{"village": v, "survey": "1", "sub": ""} for v in villages], "01-Jan-2010", "01-Jan-2026")
        res = T.run_ec_search(spec, ECRunOptions(out_dir=tmp_path, basename="t", reopen_pause_s=0, captcha_retries=retries), ask, lambda _m: None, lambda: False)
        return res, shown, len(opened)
    return go


def test_a_new_picture_comes_from_a_newly_opened_form_and_is_not_an_attempt(search):
    res, shown, opened = search(["renew", "renew", "answer"], ["empty"])
    assert res.status == "empty" and opened == 3
    assert shown == [(b"picture 1", 1), (b"picture 2", 1), (b"picture 3", 1)]


def test_a_portal_that_is_down_for_a_moment_does_not_lose_the_search(search):
    res, _shown, opened = search(["renew", "answer"], ["empty"], broken_opens=(2, 3))
    assert res.status == "empty" and opened == 4
    res, _shown, _opened = search(["renew"], broken_opens=(2, 3, 4))
    assert res.status == "failed" and "did not respond" in res.message


def test_a_failed_connection_asks_for_one_more_captcha(search):
    res, shown, opened = search(["answer", "answer"], ["network", "empty"])
    assert res.status == "empty" and opened == 2 and [a for _p, a in shown] == [1, 2]
    res, *_ = search(["answer"], ["network"], said="Http error 0: OK", retries=1)
    assert res.status == "failed" and "Http error" in res.message


def test_no_computer_records_is_an_answer_and_the_day_limit_is_named(search):
    res, *_ = search(["answer"], ["no_data"], said="No digitized data is available for this selected vilage.: V")
    assert (res.status, res.message) == ("empty", T.NO_DATA)
    res, *_ = search(["answer"], ["no_data"], villages=("Aa", "Ottiyambakkam"), said="No digitized data is available for this selected vilage.: OTTIYAMBAKKAM")
    assert res.status == "failed" and "records for Ottiyambakkam" in res.message  # the other village may well have some
    res, *_ = search(["answer"], ["limit"], said="Maximum Limit of 100 request for 1 day has been exceeded")
    assert res.status == "limit" and "limit of 100 searches a day" in res.message
    res, *_ = search(["late"])
    assert (res.status, res.message) == ("skipped", "Nobody typed the CAPTCHA in time")


# ------------------------------------------------------------------ a whole run
def plan_of(db, n):
    lay = db.get(Layout, "l1")
    lay.plan = [{**lay.plan[0], "villages": [{"village": f"V{i}", "surveys": ["1"]}]} for i in range(n)]
    db.commit()


def tasks(db):
    db.expire_all()
    return db.query(ECTask).filter_by(analysis_id="a1").all()


def test_the_wait_for_one_captcha_does_not_grow_with_new_pictures(db, monkeypatch):
    calls = []
    monkeypatch.setattr(C.broker, "request", lambda *a, **k: calls.append(("first", a[6])) or CaptchaAnswer("renew"))
    answers = iter(["renew", "answer"])
    monkeypatch.setattr(C.broker, "ask_again", lambda *a, **k: calls.append(("again", a[6])) or CaptchaAnswer(next(answers)))

    def portal(spec, opts, ask, log, cancelled):
        while ask(b"p", 1).action == "renew":
            time.sleep(0.05)
        ask(b"p", 2)  # a wrong answer: this is a new CAPTCHA with its own full wait
        return ECRunResult("empty", "x")

    monkeypatch.setattr(P, "run_ec_search", portal)
    s = {**DEFAULTS}
    P._stage_fetch("a1", P.build_tasks("a1", s), s, threading.Event())
    assert [c[0] for c in calls] == ["first", "again", "again", "first"]
    assert calls[0][1] == calls[3][1] == 1800 > calls[1][1] > calls[2][1] > 1790


def test_when_the_days_searches_are_used_up_no_more_captchas_are_asked(db, monkeypatch):
    plan_of(db, 4)
    asked = []

    def portal(spec, opts, ask, log, cancelled):
        asked.append(spec.items[0]["village"])
        return ECRunResult("limit", "The portal's limit of 100 searches a day is used up. Run it again tomorrow") if len(asked) == 2 else ECRunResult("empty", "No documents")

    monkeypatch.setattr(P, "run_ec_search", portal)
    s = {**DEFAULTS, "ec.concurrency": 1}
    P._stage_fetch("a1", P.build_tasks("a1", s), s, threading.Event())
    assert len(asked) == 2 and sorted(t.status for t in tasks(db)) == ["empty", "failed", "failed", "failed"]
    assert all("used up" in t.message for t in tasks(db) if t.status == "failed")
    assert len(P.build_tasks("a1", s)) == 4 and sorted(t.status for t in tasks(db)) == ["empty", "pending", "pending", "pending"]  # tomorrow: only those


# ------------------------------------------------------------------ restarts
def interrupted(db, status="running", stage="ec_fetch", **kw):
    a = db.get(Analysis, "a1")
    a.status, a.stage = status, stage
    for k, v in kw.items():
        setattr(a, k, v)
    db.commit()
    again = P.recover_after_restart()
    db.expire_all()
    return again


def test_a_restart_goes_on_with_only_the_searches_that_were_left(db, monkeypatch):
    plan_of(db, 4)
    P.build_tasks("a1", {**DEFAULTS})
    ts = tasks(db)
    for t, st in zip(ts, ("empty", "skipped", "captcha", "pending")):
        t.status = st
    db.commit()
    left = {ts[2].id, ts[3].id}
    assert interrupted(db) == [("a1", "run")] and db.get(Analysis, "a1").restarts == 1
    asked = []
    monkeypatch.setattr(P, "run_ec_search", lambda spec, opts, *_: asked.append(opts.basename) or ECRunResult("empty", "No documents"))
    assert P.resume([("a1", "run")]) == 1
    wait_for(lambda: not P.jobs.running("a1"))
    assert set(asked) == left and {t.id: t.status for t in tasks(db)}[ts[1].id] == "skipped"  # what a person skipped is not asked again
    a = db.get(Analysis, "a1")
    assert a.status == "plan_ready" and a.restarts == 0  # finished (no documents anywhere): the count starts again


def test_a_restart_before_the_searches_were_written_down_makes_them(db, monkeypatch):
    assert interrupted(db, stage="plan") == [("a1", "run")]
    monkeypatch.setattr(P, "run_ec_search", lambda *_: ECRunResult("empty", "No documents"))
    P.resume([("a1", "run")])
    wait_for(lambda: not P.jobs.running("a1"))
    assert [t.status for t in tasks(db)] == ["empty"]


@pytest.mark.parametrize("status,then_run,expected", [
    ("preparing", False, [("a1", "prepare")]), ("preparing", True, [("a1", "lead")]), ("plan_ready", True, [("a1", "lead")]),
    ("plan_ready", False, []), ("review", False, []), ("cancelled", False, []), ("failed", True, [])])
def test_what_goes_on_after_a_restart(db, status, then_run, expected):
    assert interrupted(db, status, "plan", then_run=then_run) == expected and db.get(Analysis, "a1").status == status


def test_work_that_keeps_stopping_the_server_is_given_up(db):
    for _ in range(P.MAX_RESTARTS):
        assert interrupted(db) == [("a1", "run")]
    assert interrupted(db) == []
    a = db.get(Analysis, "a1")
    assert a.status == "failed" and "restart" in a.error and a.restarts == 0


def test_a_server_that_goes_down_does_not_cancel_the_work(db, monkeypatch):
    P.build_tasks("a1", {**DEFAULTS})

    def portal(spec, opts, ask, log, cancelled):
        wait_for(cancelled)
        return ECRunResult("cancelled", "Cancelled")

    monkeypatch.setattr(P, "run_ec_search", portal)
    try:
        assert P.jobs.start("a1", lambda ev: P.run_analysis("a1", ev))
        wait_for(lambda: db.expire_all() or any(t.status == "running" for t in tasks(db)))
        P.jobs.stop_all()
        wait_for(lambda: not P.jobs.running("a1"))
        db.expire_all()
        assert db.get(Analysis, "a1").status == "running" and [t.status for t in tasks(db)] == ["pending"]
        assert P.recover_after_restart() == [("a1", "run")] and P.jobs.stopping is False
    finally:
        P.jobs.stopping = False


def test_old_failures_for_villages_without_records_become_an_answer(db):
    db.add(ECTask(id="t1", analysis_id="a1", layout_id="l1", status="failed", items=[{"village": "O", "survey": "1"}],
                  message="The portal did not return the EC after the search. The portal says: No digitized data is available for this selected vilage.: O"))
    db.add(ECTask(id="t2", analysis_id="a1", layout_id="l1", status="failed", items=[{"village": "O", "survey": "2"}], message="Something else"))
    db.commit()
    P.recover_after_restart()
    st = {t.id: (t.status, t.message) for t in tasks(db)}
    assert st["t1"] == ("empty", T.NO_DATA) and st["t2"][0] == "failed"
    db.query(ECTask).filter_by(id="t2").delete()
    db.commit()
    m = P.recompute_layout(db, db.get(Layout, "l1"), {**DEFAULTS})
    assert m["no_portal_data"] and m["no_data"] and not m["partial"]


def test_a_run_that_ends_at_once_is_not_shown_as_running(client, db):
    db.get(Layout, "l1").plan = []
    db.commit()
    assert client.post("/api/analyses/a1/run").status_code == 200
    wait_for(lambda: not P.jobs.running("a1"))
    a = client.get("/api/analyses/a1").json()
    assert a["analysis"]["status"] == "failed" and a["analysis"]["error"].startswith("No layout could be searched")


def test_missing_periods_reach_the_analysis_page(client, db):
    db.add(ECTask(id="t1", analysis_id="a1", layout_id="l1", status="skipped", start_date="01-Jan-2020", end_date="01-Jan-2026", req_start="01-Jan-2020", req_end="01-Jan-2026"))
    db.commit()
    g = client.get("/api/analyses/a1").json()["layouts"][0]["gaps"]
    assert g == [{"start": "2020-01-01", "end": "2026-01-01", "why": "The CAPTCHA was skipped", "retry": True, "sales": True}]


# ------------------------------------------------------------------ missing periods
def T_(id, status, a, b, **kw):
    return ECTask(id=id, layout_id="l1", status=status, start_date=a, end_date=b, **{"req_start": a, "req_end": b, "parent_id": "", "message": "", "signature": "", **kw})


def short(gaps):
    return [(g["start"], g["end"], g["why"], g["retry"], g["sales"]) for g in gaps]


def test_every_missing_period_has_its_reason():
    ts = [
        T_("r", "split", "22-Dec-2007", "20-Feb-2025", req_end="01-Jan-2027", req_start="22-Dec-2006"),
        T_("a", "done", "07-Jul-2021", "20-Feb-2025", parent_id="r"),
        T_("b", "skipped", "21-Nov-2017", "06-Jul-2021", parent_id="r", message="Nobody typed the CAPTCHA in time"),
        T_("c", "failed", "01-Jan-2012", "20-Nov-2017", parent_id="r", message="The portal did not return the EC after the search. The portal says: Http error 0: OK"),
        T_("d", "empty", "22-Dec-2007", "31-Dec-2011", parent_id="r", message="Not searched: the old land history is switched off in Settings"),
    ]
    assert short(G.gaps(ts, since=date(2020, 1, 1))) == [
        ("2025-02-21", "2027-01-01", "The portal's records for this village end on 20-Feb-2025", False, True),
        ("2017-11-21", "2021-07-06", "Nobody typed the CAPTCHA in time", True, True),
        ("2012-01-01", "2017-11-20", "The portal did not answer", True, False),
        ("2007-12-22", "2011-12-31", "The older land history is switched off in Settings", False, False),
        ("2006-12-22", "2007-12-21", "The portal's records for this village start on 22-Dec-2007", False, False),
    ]


def test_a_complete_ec_has_no_gap_and_uploads_are_left_out():
    assert G.gaps([T_("a", "done", "01-Jan-2010", "01-Jan-2026"), T_("u", "done", "", "", signature="upload-1")]) == []
    no = T_("n", "empty", "01-Jan-2010", "01-Jan-2026", message=T.NO_DATA)
    assert short(G.gaps([no])) == [("2010-01-01", "2026-01-01", "The portal has no computer records for this village and period", False, True)]


def test_searches_saved_before_the_asked_end_was_kept():
    done = datetime(2026, 12, 27, 10, 0)
    assert G.gaps([T_("a", "done", "01-Jan-2010", "26-Dec-2026", req_end="", searched_at=done)]) == []
    g = G.gaps([T_("a", "done", "01-Jan-2010", "30-Jul-2025", req_end="", searched_at=done)])
    assert [(x["start"], x["end"]) for x in g] == [("2025-07-31", "2026-12-26")]
    parts = [T_("r", "split", "01-Jan-2010", "26-Dec-2026", req_end=""), T_("x", "done", "01-Jan-2020", "26-Dec-2026", parent_id="r", req_end="", searched_at=done),
             T_("y", "done", "01-Jan-2010", "31-Dec-2019", parent_id="r", req_end="", searched_at=done)]
    assert G.gaps(parts) == []


@pytest.mark.parametrize("status,message,why", [
    ("failed", "The portal's limit of 100 searches a day is used up. Run it again tomorrow", "searches for the day were used up"),
    ("failed", "The portal did not return the EC after the search. The portal says: Maximum Limit of 100 request for 1 day has been exceeded", "searches for the day were used up"),
    ("failed", "More than 200 entries, and it would need more than 8 parts", "More than 200 entries"), ("failed", "CAPTCHA rejected 3 times", "wrong too often"),
    ("failed", "Could not parse the EC PDF: x", "could not be read"), ("pending", "", "Not searched yet"), ("skipped", "CAPTCHA skipped by user", "was skipped"),
    ("failed", "The portal has no computer records for X. Take it out of the plan and run again", "no computer records for X"),
    ("failed", "Could not add survey 1 (V): no confirmation from portal", "did not accept a survey number")])
def test_reasons_in_plain_words(status, message, why):
    assert why in G.reason(T_("a", status, "01-Jan-2010", "01-Jan-2026", message=message))
