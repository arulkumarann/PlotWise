"""The portal shows at most 200 entries and offers to email the rest. Such a search is split into shorter periods. Also: what a
re-run repeats (only what failed), and that a replaced search never leaves its rows behind to be counted twice."""
import threading
from datetime import date, timedelta

import pytest

from app.db import SessionLocal
from app.models import Analysis, ECEntry, ECTask, Layout, now
from app.services import ec_dates as D
from app.services import pipeline as P
from app.services.tnreginet import TOO_MANY_RE, ECRunResult
from app.services.tnrera import base_surveys
from app.settings_schema import DEFAULTS

LAUNCH = date(2024, 12, 20)
OLD_MSG = ("The portal did not return the EC after the search. The portal says: Number of Schedules for provided search criteria is more "
           "than 200.Please provide the email address and EC pdf will be sent on the same. (debug files saved)")


def S(**over):
    return {**DEFAULTS, "ec.concurrency": 1, **over}


@pytest.fixture()
def db(client):
    with SessionLocal() as s:
        s.add(Analysis(id="a1", name="x"))
        s.add(Layout(id="l1", analysis_id="a1", project_name="Castle", launch_date=LAUNCH, survey_numbers=["1/6"],
                     plan=[{"zone": "Z", "district": "D", "sro": "Thiruporur", "villages": [{"village": "Venpedu", "surveys": ["1"]}]}]))
        s.commit()
        yield s


def days(t):
    return (D.parse(t.end_date) - D.parse(t.start_date)).days + 1


def tasks(db):
    db.expire_all()
    return db.query(ECTask).filter_by(analysis_id="a1").all()


def portal(per_day_after_launch=1.0, before=0.01, calls=None):
    """A fake portal that answers like the real one: over 200 entries -> only by email."""
    def run(spec, opts, ask, log, cancelled):
        a, b = D.parse(spec.start_date), D.parse(spec.end_date)
        n = sum((per_day_after_launch if a + timedelta(days=i) >= LAUNCH else before) for i in range((b - a).days + 1))
        if calls is not None:
            calls.append((spec.start_date, spec.end_date, round(n)))
        if n > 200:
            return ECRunResult("too_many", "More than 200 entries", start_used=spec.start_date, end_used=spec.end_date)
        return ECRunResult("empty", "nothing", start_used=spec.start_date, end_used=spec.end_date)
    return run


def go(monkeypatch, fake, **over):
    monkeypatch.setattr(P, "run_ec_search", fake)
    s = S(**over)
    ids = P.build_tasks("a1", s)
    P._stage_fetch("a1", ids, s, threading.Event())
    return ids


def test_the_portals_message_is_recognised_in_both_forms():
    assert TOO_MANY_RE.search("Number of Schedules for provided search criteria is more than 200.Please provide the email address")
    assert TOO_MANY_RE.search("Please enter name and E-mail Id. Encumbrance Certificate will be sent to the provided e-mail Id.")
    assert not TOO_MANY_RE.search("Data Availability Period for Village Karanai") and not TOO_MANY_RE.search("No Documents registered")


def test_a_big_search_becomes_touching_periods_that_cover_everything_once(db, monkeypatch):
    calls = []
    go(monkeypatch, portal(calls=calls))
    ts = tasks(db)
    leaves = sorted((t for t in ts if t.status != "split"), key=lambda t: D.parse(t.start_date))
    assert all(t.status == "empty" for t in leaves) and len(leaves) >= 3
    root = next(t for t in ts if not t.parent_id)
    assert root.status == "split" and D.parse(leaves[0].start_date) == D.parse(root.start_date) and D.parse(leaves[-1].end_date) == D.parse(root.end_date)
    for a, b in zip(leaves, leaves[1:]):  # no gap (a missed sale) and no overlap (a sale counted twice)
        assert D.parse(b.start_date) - D.parse(a.end_date) == timedelta(days=1)
    first_two = [c[:2] for c in calls[1:3]]
    assert first_two[0][1] == root.end_date and D.parse(first_two[0][0]) == LAUNCH - timedelta(days=182)  # recent sales are asked first
    older = next(t for t in ts if t.part == "older land history")
    assert older.status == "empty"  # the old history needed one CAPTCHA only


def test_it_stops_at_the_limit_of_parts_and_says_why(db, monkeypatch):
    calls = []
    go(monkeypatch, portal(per_day_after_launch=50, calls=calls), **{"ec.max_parts": 3})
    ts = tasks(db)
    assert sum(1 for t in ts if t.status != "split") == 3 and len(calls) <= 5
    bad = [t for t in ts if t.status == "failed"]
    assert bad and all("more than 3 parts" in t.message or "too short to split" in t.message for t in bad)


def test_a_search_that_failed_this_way_before_is_split_without_spending_a_captcha_on_it(db, monkeypatch):
    s = S()
    tid = P.build_tasks("a1", s)[0]
    t = db.get(ECTask, tid)
    t.status, t.message, t.start_date, t.end_date = "failed", OLD_MSG, "20-Dec-2009", "26-Dec-2026"  # exactly what the server has
    db.commit()
    calls = []
    go(monkeypatch, portal(per_day_after_launch=0.1, calls=calls))
    assert ("20-Dec-2009", "26-Dec-2026") not in [c[:2] for c in calls] and len(calls) == 2
    assert sorted(t.status for t in tasks(db)) == ["empty", "empty", "split"]


def test_a_rerun_repeats_only_the_part_that_failed(db, monkeypatch):
    def flaky(spec, opts, ask, log, cancelled):
        if D.parse(spec.end_date) < LAUNCH:
            return ECRunResult("skipped", "CAPTCHA skipped by user", start_used=spec.start_date, end_used=spec.end_date)
        return portal()(spec, opts, ask, log, cancelled)

    go(monkeypatch, flaky)
    before = {t.id for t in tasks(db)}
    calls = []
    go(monkeypatch, portal(calls=calls))
    assert len(calls) == 1 and D.parse(calls[0][1]) < LAUNCH and {t.id for t in tasks(db)} == before
    calls.clear()
    go(monkeypatch, portal(calls=calls))
    assert calls == []  # everything is there: no CAPTCHA at all


def test_a_finished_search_is_reused_on_another_day_until_it_is_old(db, monkeypatch):
    go(monkeypatch, portal(per_day_after_launch=0.1))
    t = tasks(db)[0]
    t.signature, t.end_date = "yesterdays-request", "25-Dec-2026"  # the end date moves every day
    db.commit()
    calls = []
    go(monkeypatch, portal(per_day_after_launch=0.1, calls=calls))
    assert calls == [] and [x.id for x in tasks(db)] == [t.id]
    t = tasks(db)[0]
    t.searched_at = now() - timedelta(days=45)
    db.commit()
    go(monkeypatch, portal(per_day_after_launch=0.1, calls=calls))
    assert len(calls) == 1 and len(tasks(db)) == 1  # older than 30 days: asked again


def test_a_replaced_search_takes_its_rows_with_it(db, monkeypatch):
    go(monkeypatch, portal(per_day_after_launch=0.1))
    old = tasks(db)[0]
    db.add(ECEntry(analysis_id="a1", layout_id="l1", task_id=old.id, doc_no="1/2025"))
    up = ECTask(analysis_id="a1", layout_id="l1", signature="upload-1", status="done")
    db.add(up), db.flush()
    db.add(ECEntry(analysis_id="a1", layout_id="l1", task_id=up.id, doc_no="2/2025"))
    db.get(Layout, "l1").plan = [{"zone": "Z", "district": "D", "sro": "Thiruporur", "villages": [{"village": "Venpedu", "surveys": ["99"]}]}]
    db.commit()
    go(monkeypatch, portal(per_day_after_launch=0.1))
    db.expire_all()
    assert [e.doc_no for e in db.query(ECEntry).all()] == ["2/2025"]  # not counted twice; the EC you uploaded is untouched
    assert P.forget_searches("a1") == 1
    db.expire_all()
    assert [t.signature for t in tasks(db)] == ["upload-1"] and db.query(ECEntry).count() == 1


def test_a_search_with_more_surveys_than_needed_still_answers(db, monkeypatch):
    lay = db.get(Layout, "l1")
    lay.plan = [{"zone": "Z", "district": "D", "sro": "Thiruporur", "villages": [{"village": "Venpedu", "surveys": ["995", "996", "1"]}]}]
    db.commit()
    go(monkeypatch, portal(per_day_after_launch=0.1))
    lay = db.get(Layout, "l1")
    lay.plan = [{"zone": "Z", "district": "D", "sro": "Thiruporur", "villages": [{"village": "Venpedu", "surveys": ["995", "996"]}]}]
    db.commit()
    calls = []
    go(monkeypatch, portal(per_day_after_launch=0.1, calls=calls))
    assert calls == []


def test_sub_divisions_with_letters_are_not_new_survey_numbers():
    assert base_surveys(["995/1", "996/1A2", "1A3", "1B", "1C1", "1D1"]) == ["995", "996"]  # was also survey 1: someone else's land
    assert base_surveys(["233/1A1", "235/1", "2A", "235/3A"]) == ["233", "235"]
    assert base_surveys(["41/9", "41/10", "41/11part"]) == ["41"] and base_surveys(["12A", "13B"]) == ["12", "13"]
    assert base_surveys(["505/2of'A'Village"]) == ["505"] and base_surveys(["996/1A", "2", "1007"]) == ["996", "1007"]


def test_the_old_land_history_can_be_left_out_to_save_captchas(db, monkeypatch):
    calls = []
    go(monkeypatch, portal(per_day_after_launch=0.2, before=0.1, calls=calls), **{"ec.split_history": False})
    assert len(calls) == 2 and D.parse(calls[1][0]) == LAUNCH - timedelta(days=182)  # the big one, then only the sales since the launch
    old = next(t for t in tasks(db) if t.part == P.HISTORY)
    assert old.status == "empty" and "switched off" in old.message
    calls.clear()
    go(monkeypatch, portal(calls=calls), **{"ec.split_history": False})
    assert calls == []


def test_recent_sales_of_every_layout_come_before_any_old_history(db, monkeypatch):
    db.add(Layout(id="l2", analysis_id="a1", project_name="Other", launch_date=LAUNCH, sort=1,
                  plan=[{"zone": "Z", "district": "D", "sro": "Thiruporur", "villages": [{"village": "Kattur", "surveys": ["124"]}]}]))
    db.commit()
    for tid in P.build_tasks("a1", S()):
        t = db.get(ECTask, tid)
        t.status, t.message = "failed", OLD_MSG
    db.commit()
    calls = []
    go(monkeypatch, portal(per_day_after_launch=0.1, calls=calls))
    assert [D.parse(c[1]) > LAUNCH for c in calls] == [True, True, False, False]


def test_a_failed_search_with_wrong_survey_numbers_is_asked_again_with_the_right_ones(db, monkeypatch):
    t = db.get(ECTask, P.build_tasks("a1", S())[0])
    t.items = [{"village": "Venpedu", "survey": x, "sub": ""} for x in ("1", "2", "3")]
    t.status, t.message, t.signature = "failed", OLD_MSG, "old"
    db.commit()
    seen = []

    def fake(spec, *a):
        seen.append([i["survey"] for i in spec.items])
        return ECRunResult("empty", "x", start_used=spec.start_date, end_used=spec.end_date)

    go(monkeypatch, fake)
    assert seen == [["1"]] and len(tasks(db)) == 1
