"""Several Jina keys: used strictly in order, the next one only when the one before has no credit left. A pretend Jina, no real key or request."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app import config
from app.config import Env, env
from app.models import LeadLog
from app.db import SessionLocal
from app.services import jina_keys as J, plain, websearch as W
from app.services.websearch import SearchError


class Jina:
    """Every key has a balance; a search costs 10,000 tokens."""

    def __init__(self, **left):
        self.left, self.used, self.looks, self.answer, self.says_balance, self.down = left, [], 0, None, True, False
        self.net = httpx.MockTransport(self.handle)

    def handle(self, req):
        if self.down:
            raise httpx.ConnectError("no network")
        key = req.headers["authorization"].removeprefix("Bearer ")
        home = req.url.host == "r.jina.ai" and req.url.path == "/"
        self.looks += home
        if key not in self.left:
            return httpx.Response(401, json={"code": 401, "name": "AuthenticationFailedError"})
        if home:
            return httpx.Response(200, json={"data": {"usage1": "x", **({"balanceLeft": self.left[key]} if self.says_balance else {})}})
        self.used.append(key)
        if self.answer:
            return httpx.Response(self.answer, json={})
        if self.left[key] <= 0:
            return httpx.Response(402, json={"name": "InsufficientBalanceError"})
        self.left[key] -= 10_000
        if req.url.host == "r.jina.ai":
            return httpx.Response(200, json={"data": {"content": "page text"}})
        return httpx.Response(200, json={"data": [{"title": "t", "url": "https://x.com/1", "description": key}]})

    def search(self):
        return W.search("jina", "plots", [], 5, self.net)[0].snippet  # the key that answered


@pytest.fixture(autouse=True)
def fresh(client, monkeypatch):
    monkeypatch.setattr(J, "_states", {})
    monkeypatch.setattr(J, "_last_check", 0.0)


def have(monkeypatch, plain_key="", **numbered):
    monkeypatch.setattr(env(), "jina_numbered", {int(n.removeprefix("k")): k for n, k in numbered.items()})
    monkeypatch.setattr(env(), "jina_api_key", plain_key)


def states():
    return {r["name"].removeprefix("JINA_API_KEY").strip("_") or "-": r["state"] for r in J.status()}


def logged():
    with SessionLocal() as db:
        return [(x.level, x.message) for x in db.query(LeadLog).filter(LeadLog.message.contains("JINA_API_KEY")).order_by(LeadLog.id)]


# ------------------------------------------------------------------ reading the names
def test_numbered_keys_are_read_from_the_env_file_with_gaps_and_up_to_twenty_and_more(tmp_path, monkeypatch):
    f = tmp_path / "x.env"
    f.write_text("JINA_API_KEY = old\nJINA_API_KEY_10 = ten\nJINA_API_KEY_2 = two\njina_api_key_1=one\nJINA_API_KEY_3=\nJINA_API_KEY4='four'\nJINA_API_KEY_20=twenty\nJINA_API_KEY_5=two\nJINA_API_KEY_X=no\n", encoding="utf-8")
    monkeypatch.setattr(config, "ENV_FILES", (f, tmp_path / "missing.env"))
    monkeypatch.setenv("JINA_API_KEY_2", "from the computer")
    monkeypatch.setenv("JINA_API_KEY_7", "seven")
    e = Env(jina_api_key="old")
    e.jina_numbered = config._numbered_jina_keys()
    assert e.jina_keys == [("JINA_API_KEY_1", "one"), ("JINA_API_KEY_2", "two"), ("JINA_API_KEY_4", "four"), ("JINA_API_KEY_7", "seven"), ("JINA_API_KEY_10", "ten"),
                           ("JINA_API_KEY_20", "twenty"), ("JINA_API_KEY", "old")]  # 10 comes after 2, a blank one and a repeated one are left out


def test_the_old_single_key_still_works_alone(monkeypatch):
    have(monkeypatch, "only")
    jina = Jina(only=50_000)
    assert jina.search() == "only" and W.configured_providers() == ["jina"] and states() == {"-": "in_use"}
    have(monkeypatch)
    assert W.configured_providers() == [] and J.status() == [] and W.account_error() == ""


# ------------------------------------------------------------------ the order
def test_the_next_key_is_used_only_when_the_one_before_is_used_up(monkeypatch):
    have(monkeypatch, "last", k1="a", k2="b", k3="c")
    jina = Jina(a=30_000, b=20_000, c=10_000, last=10_000)
    assert [jina.search() for _ in range(7)] == ["a", "a", "a", "b", "b", "c", "last"]
    assert jina.used == ["a", "a", "a", "a", "b", "b", "b", "c", "c", "last"]  # a used up key is asked once more, then never again
    with pytest.raises(SearchError) as e:
        jina.search()
    assert plain.web(e.value) == "none of the 4 Jina keys works, their credit is used up (add credit, or add another Jina key on the server)"
    assert states() == {"1": "used_up", "2": "used_up", "3": "used_up", "-": "used_up"}
    assert [m for _, m in logged()] == ["JINA_API_KEY_1 has no Jina credit left. JINA_API_KEY_2 is used now", "JINA_API_KEY_2 has no Jina credit left. JINA_API_KEY_3 is used now",
                                        "JINA_API_KEY_3 has no Jina credit left. JINA_API_KEY is used now",
                                        "JINA_API_KEY has no Jina credit left, and no other Jina key works. Website prices wait for new credit or another key"]


def test_reading_pages_moves_on_too(monkeypatch):
    have(monkeypatch, k1="a", k2="b")
    jina = Jina(a=0, b=50_000)
    assert W.read_jina("https://x.com/1", jina.net) == "page text" and jina.used == ["a", "b"]


def test_a_gap_or_a_wrong_key_is_passed_over(monkeypatch):
    have(monkeypatch, k2="wrong", k9="good")
    jina = Jina(good=50_000)
    assert jina.search() == "good" and states() == {"2": "refused", "9": "in_use"}
    assert logged()[0][1] == "JINA_API_KEY_2 is not accepted by Jina. JINA_API_KEY_9 is used now"
    have(monkeypatch, k1="wrong", k2="wrong2")
    with pytest.raises(SearchError) as e:
        jina.search()
    assert plain.web(e.value).startswith("none of the 2 Jina keys is accepted")


@pytest.mark.parametrize("code,said", [(429, "too many website searches at once"), (503, "the websites did not answer"), (500, "the websites did not answer")])
def test_what_is_not_about_the_key_never_starts_the_next_one(monkeypatch, code, said):
    have(monkeypatch, k1="a", k2="b")
    jina = Jina(a=50_000, b=50_000)
    jina.answer = code
    with pytest.raises(SearchError) as e:
        jina.search()
    assert plain.web(e.value).startswith(said) and jina.used == ["a"] and states() == {"1": "in_use", "2": "ready"}
    jina.answer, jina.down = None, True
    with pytest.raises(httpx.ConnectError):
        jina.search()
    assert states() == {"1": "in_use", "2": "ready"}


def test_many_searches_at_once_all_get_an_answer_when_the_key_runs_out_in_between(monkeypatch):
    have(monkeypatch, k1="a", k2="b", k3="c")
    jina = Jina(a=100_000, b=50_000, c=900_000)
    with ThreadPoolExecutor(12) as ex:
        got = list(ex.map(lambda _: jina.search(), range(60)))
    assert len(got) == 60 and set(got) == {"a", "b", "c"} and states() == {"1": "used_up", "2": "used_up", "3": "in_use"}
    assert len(logged()) == 2  # each change is told once, not by every search


# ------------------------------------------------------------------ the tokens left
def test_the_tokens_left_are_read_and_a_used_up_key_is_known_before_it_is_tried(monkeypatch):
    have(monkeypatch, "old", k1="a", k2="b", k3="bad")
    jina = Jina(old=-63_433, a=0, b=10_000_000)
    J.check(jina.net)
    assert [(r["name"], r["left"], r["state"]) for r in J.status()] == [("JINA_API_KEY_1", 0, "used_up"), ("JINA_API_KEY_2", 10_000_000, "in_use"), ("JINA_API_KEY_3", None, "refused"), ("JINA_API_KEY", -63_433, "used_up")]
    assert jina.search() == "b" and jina.used == ["b"]  # 1 was not even asked
    assert [m for _, m in logged()] == ["JINA_API_KEY_1 has no Jina credit left. JINA_API_KEY_2 is used now", "JINA_API_KEY_3 is not accepted by Jina. JINA_API_KEY_2 is used now",
                                        "JINA_API_KEY has no Jina credit left. JINA_API_KEY_2 is used now"]  # the key named is always one that works


def test_a_key_with_new_credit_is_used_again_and_comes_first(monkeypatch):
    have(monkeypatch, k1="a", k2="b")
    jina = Jina(a=10_000, b=50_000)
    assert [jina.search() for _ in range(2)] == ["a", "b"]
    jina.left["a"] = 1_000_000
    J.check(jina.net)
    assert jina.search() == "a" and ("ok", "JINA_API_KEY_1 works again. JINA_API_KEY_1 is used now") in logged()


def test_when_no_key_works_new_credit_is_noticed_by_the_next_search_but_jina_is_not_asked_all_the_time(monkeypatch):
    have(monkeypatch, k1="a", k2="b")
    jina = Jina(a=0, b=0)
    for _ in range(5):
        with pytest.raises(SearchError):
            jina.search()
    assert jina.used == ["a", "b"] and jina.looks == 2  # both were asked once, then their balance was read once
    assert "none of the 2 Jina keys" in W.account_error()
    jina.left["b"] = 50_000
    monkeypatch.setattr(J, "_last_check", time.time() - J.CHECK_AGAIN_S - 1)
    assert jina.search() == "b" and W.account_error() == ""


def test_what_cannot_be_found_out_changes_nothing(monkeypatch):
    have(monkeypatch, k1="a", k2="b")
    jina = Jina(a=0, b=20_000)
    J.check(jina.net)
    jina.down = True
    J.check(jina.net)
    assert states() == {"1": "used_up", "2": "in_use"}
    jina.down, jina.says_balance = False, False  # Jina's page no longer names the balance: the keys are simply tried in order again
    J.check(jina.net)
    assert states() == {"1": "in_use", "2": "ready"} and jina.search() == "b"


def test_the_background_loop_checks_now_and_then(monkeypatch):
    calls = []
    monkeypatch.setattr(J, "check", lambda: calls.append(1))
    have(monkeypatch)
    J.check_if_due()
    assert not calls  # no key, nothing to check
    have(monkeypatch, k1="a")
    J.check_if_due()
    monkeypatch.setattr(J, "_last_check", time.time() - J.CHECK_EMPTY_S - 1)
    J.check_if_due()
    assert len(calls) == 1  # the key works: every 30 minutes is enough
    J._set([("JINA_API_KEY_1", "a", J.USED_UP, 0)], False)
    J.check_if_due()
    assert len(calls) == 2


def test_two_checks_at_once_are_one(monkeypatch):
    have(monkeypatch, k1="a")
    gate, calls = threading.Event(), []
    monkeypatch.setattr(J, "_look", lambda k, t: calls.append(k) or gate.wait(3) and ("", 5))
    t = threading.Thread(target=J.check)
    t.start()
    while not calls:
        time.sleep(0.01)
    J.check()
    gate.set()
    t.join(3)
    assert calls == ["a"]


def test_the_page_shows_names_and_tokens_but_never_a_key(client, monkeypatch):
    have(monkeypatch, k1="jina_SECRETONE", k2="jina_SECRETTWO")
    jina = Jina(jina_SECRETONE=0, jina_SECRETTWO=70_000)
    real = J.check
    monkeypatch.setattr(J, "check", lambda: real(jina.net))
    r = client.post("/api/jina-keys/check")
    assert [(k["name"], k["left"], k["state"]) for k in r.json()] == [("JINA_API_KEY_1", 0, "used_up"), ("JINA_API_KEY_2", 70_000, "in_use")]
    assert client.get("/api/jina-keys").json() == r.json()
    for path in ("/api/jina-keys", "/api/meta", "/api/leads/summary", "/api/leads/log"):
        assert "SECRET" not in client.get(path).text
    from app.services import lead_log
    assert "SECRET" not in lead_log.safe("error with jina_SECRETONE and jina_SECRETTWO")
