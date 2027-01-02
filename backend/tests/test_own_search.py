"""Main and backup web search: who is asked, when the backup takes over, and a website that refuses is left alone."""
import time

import httpx
import pytest

from app.services import area_prices, lead_log, own_search as O, websearch as W
from app.settings_schema import DEFAULTS


@pytest.fixture()
def both(monkeypatch):
    """Jina has a key and our own search is installed. `said` = lines of the Activity log."""
    said = []
    monkeypatch.setattr(W, "configured_providers", lambda: ["jina", "own", "serper"])
    monkeypatch.setattr(lead_log, "log", lambda kind, text, *a, **k: said.append(text))
    W._said.clear()
    return said


def hit(name):
    return lambda q, d, n, t=None: [W.Hit(f"{name}: {q}", f"https://{name}.com/1", "x", "", name)]


def fails(why):
    def f(*a, **k):
        raise W.SearchError(why)
    return f


def test_settings_choose_main_and_backup(both):
    pick = lambda main, backup: W.chain({**DEFAULTS, "web.provider": main, "web.backup": backup})  # noqa: E731
    assert pick("auto", "auto") == "jina+own" and pick("own", "auto") == "own+jina" and pick("own", "none") == "own"
    assert pick("jina", "serper") == "jina+serper" and pick("jina", "jina") == "jina" and pick("auto", "brave") == "jina"  # the same one twice, or one without a key, is no backup
    assert pick("brave", "own") == "own"  # the main one is not there: the backup does the work
    assert W.one_site("own+jina") and W.can_read("serper+own") and not W.can_read("serper")


def test_backup_takes_over_only_on_a_failure(both, monkeypatch):
    monkeypatch.setitem(W._PROVIDERS, "jina", hit("jina"))
    monkeypatch.setitem(W._PROVIDERS, "own", hit("own"))
    assert W.search("jina+own", "q", [], 5)[0].provider == "jina"
    monkeypatch.setitem(W._PROVIDERS, "jina", lambda *a: [])
    assert W.search("jina+own", "q", [], 5) == [] and both == []  # nothing found is an answer
    monkeypatch.setitem(W._PROVIDERS, "jina", fails("Jina search failed: HTTP 402 x"))
    assert W.search("jina+own", "q", [], 5)[0].provider == "own" and W.search("jina+own", "q", [], 5)
    assert len(both) == 1 and "credit is used up" in both[0] and "our own search" in both[0]  # said once, not for every search
    monkeypatch.setitem(W._PROVIDERS, "own", fails("Own search: refusing"))
    with pytest.raises(W.SearchError, match="402"):  # both failed: the main one's reason is told
        W.search("jina+own", "q", [], 5)


def test_backup_reader_and_a_site_that_refuses(both, monkeypatch):
    asked = []
    reader = lambda name, text: lambda url, t: asked.append(name) or text  # noqa: E731
    monkeypatch.setitem(W._READERS, "jina", reader("jina", ""))
    monkeypatch.setitem(W._READERS, "own", reader("own", "page"))
    assert W.read("jina+own", "https://a.com") == "page" and asked == ["jina", "own"]

    def refused(url, t):
        raise W.SiteRefused("no")
    monkeypatch.setitem(W._READERS, "own", refused)
    asked.clear()
    assert W.read("own+jina", "https://a.com") == "" and asked == []  # nobody else is sent to a site that said no


def test_no_warning_about_jina_while_our_own_search_works(both, monkeypatch):
    monkeypatch.setattr(W.jina_keys, "no_key_works", lambda: "HTTP 402 with all 3 keys")
    assert "credit" in W.account_error("jina") and W.account_error("jina+own") == ""


def answers(path_to):
    def f(req):
        r = path_to[req.url.path]
        return r if isinstance(r, httpx.Response) else httpx.Response(200, json=r)
    return httpx.MockTransport(f)


def test_what_our_own_service_says():
    net = answers({"/search": {"data": [{"title": "T", "url": "https://a.com/1", "description": "D" * 900}, {"title": "no address", "url": ""}]},
                   "/read": {"data": {"content": " text ", "status": "200"}}})
    h, = W.search_own("q", ["a.com"], 5, net)
    assert (h.title, h.host, len(h.snippet), h.provider) == ("T", "a.com", 700, "own") and W.read_own("https://a.com/1", net) == "text"
    with pytest.raises(W.SiteRefused):
        W.read_own("https://a.com/1", answers({"/read": {"data": {"content": "", "blocked": True}}}))
    with pytest.raises(W.SearchError, match="refusing"):
        W.search_own("q", [], 5, answers({"/search": httpx.Response(503, json={"detail": "x"})}))


def test_it_is_not_started_when_not_installed():
    assert not O.installed() and not O.status()["running"]
    with pytest.raises(W.SearchError, match="not installed"):
        W.search_own("q", [], 5)


def test_a_failed_start_is_not_repeated_at_once(monkeypatch, tmp_path):
    starts = []

    class Dead:
        def poll(self): return 1
        def terminate(self): pass
    monkeypatch.setattr(O, "installed", lambda: True)
    monkeypatch.setattr(O, "_start", lambda: starts.append(1) or Dead())
    monkeypatch.setattr(O, "_failed", (0.0, ""))
    for _ in range(3):
        with pytest.raises(O.OwnSearchError, match="did not start"):
            O.search("q", "", 5)
    assert starts == [1]
    monkeypatch.setattr(O, "_failed", (time.time() - O.FAIL_REST_S - 1, "x"))
    with pytest.raises(O.OwnSearchError):
        O.search("q", "", 5)
    assert starts == [1, 1]
    monkeypatch.setattr(O, "_failed", (0.0, ""))


def test_area_prices_use_the_chain(both, monkeypatch):
    seen = []
    monkeypatch.setattr(W, "search", lambda p, q, d, n, t=None: seen.append(("search", p)) or [W.Hit("plots", "https://a.com/1", "₹ 30 lakh 1200 sqft", "", p)])
    monkeypatch.setattr(W, "read", lambda p, url, t=None: seen.append(("read", p)) or "₹ 30 lakh 1200 sqft " * 30)
    hits = area_prices.find_pages([{"village": "Testur", "taluk": "T", "district": "D"}], "own+jina", 2, [])
    assert len(hits) == 1 and {p for _, p in seen} == {"own+jina"} and ("read", "own+jina") in seen and "30 lakh" in hits[0].snippet
