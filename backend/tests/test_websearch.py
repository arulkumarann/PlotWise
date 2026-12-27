import time

import httpx
import pytest

from app.config import env
from app.services import websearch as W


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    e = env()
    monkeypatch.setattr(e, "jina_api_key", "k-jina")
    monkeypatch.setattr(e, "tavily_api_key", "k-tav")
    monkeypatch.setattr(e, "serper_api_key", "k-ser")
    monkeypatch.setattr(e, "brave_api_key", "k-bra")
    W._cache.clear()


def jina_transport(log=None, read_delay=0.0):
    def handler(req: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append((req.url.host, dict(req.headers), str(req.url)))
        if req.url.host == "s.jina.ai":
            site = req.headers.get("x-site", "")
            if site == "verified.realestate":
                data = [{"title": "MAGIZHCHI NAGAR - TNRERA/35/LO/0003/2026", "url": "https://verified.realestate/rera/abc",
                         "description": "Registration for layout with 48 Plots"}]
            else:
                data = [{"title": "Magizhchi Nagar Karanai plots", "url": "https://www.magicbricks.com/magizhchi", "description": "plots in Karanai"},
                        {"title": "Unrelated Garden", "url": "https://example.com/other", "description": "nothing about it"}]
            return httpx.Response(200, json={"code": 200, "data": data})
        if req.url.host == "r.jina.ai":
            time.sleep(read_delay)
            return httpx.Response(200, json={"data": {"content": "Magizhchi Nagar\n" + "Total No of Plots : 48\n" * 30}})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_provider_choice():
    assert W.configured_providers() == ["jina", "tavily", "serper", "brave"]
    assert W.pick_provider("auto") == "jina" and W.pick_provider("serper") == "serper" and W.pick_provider("nope") == ""


def test_relevance_uses_the_distinctive_words_of_the_name():
    assert W.distinctive_tokens("Magizhchi Nagar") == ["magizhchi"]
    assert W.distinctive_tokens("Coastal Crest") == ["coastal", "crest"]
    keep = W.Hit("Magizhchi Nagar plots", "https://a.com/1", "x")
    drop = W.Hit("Another Nagar", "https://a.com/2", "nothing")
    assert W.is_relevant(keep, "Magizhchi Nagar") and not W.is_relevant(drop, "Magizhchi Nagar")


def test_focus_keeps_the_head_and_the_lines_about_the_layout():
    body = "\n".join(["head line"] * 5 + ["filler"] * 400 + ["Magizhchi Nagar total plots 48"] + ["filler"] * 400)
    out = W.focus(body, "Magizhchi Nagar", limit=600)
    assert "Magizhchi Nagar total plots 48" in out and len(out) <= 700


def test_research_searches_in_parallel_filters_noise_and_reads_the_best_pages():
    log: list = []
    hits = W.research("Magizhchi Nagar", "Karanai", "Chengalpattu", "A Padmanaban", provider="jina",
                      domains=["verified.realestate", "magicbricks.com"], n=6, read_pages=3,
                      rera_no="TNRERA/35/LO/0003/2026", transport=jina_transport(log))
    urls = [h.url for h in hits]
    assert "https://example.com/other" not in urls  # not about this layout
    assert hits[0].host == "verified.realestate"  # the RERA mirror is ranked first
    assert any(h[1].get("x-site") == "verified.realestate" for h in log if h[0] == "s.jina.ai")  # in-site search for RERA layouts
    assert sum(1 for h in log if h[0] == "s.jina.ai") == 3
    assert "Total No of Plots : 48" in hits[0].snippet  # page content was read and attached
    assert all(h[1].get("authorization") == "Bearer k-jina" for h in log)


def test_a_slow_page_is_abandoned_not_waited_for(monkeypatch):
    monkeypatch.setattr(W, "READ_WAIT_S", 0.4)
    t = time.time()
    hits = W.research("Magizhchi Nagar", "Karanai", "Chengalpattu", "", provider="jina", domains=[], n=6, read_pages=2,
                      transport=jina_transport(read_delay=3))
    assert time.time() - t < 2.0 and hits  # still returns the search results quickly
    assert all("Total No of Plots" not in h.snippet for h in hits)


def test_all_searches_failing_raises_a_clear_error():
    bad = httpx.MockTransport(lambda r: httpx.Response(401, text="bad key"))
    with pytest.raises(W.SearchError):
        W.research("X Nagar", "v", "d", "", provider="jina", domains=[], n=4, read_pages=0, transport=bad)


def test_other_providers_are_parsed():
    t = httpx.MockTransport(lambda r: {
        "api.tavily.com": httpx.Response(200, json={"results": [{"title": "T", "url": "https://t.com", "content": "c"}]}),
        "google.serper.dev": httpx.Response(200, json={"organic": [{"title": "S", "link": "https://s.com", "snippet": "sn"}]}),
        "api.search.brave.com": httpx.Response(200, json={"web": {"results": [{"title": "B", "url": "https://b.com", "description": "d"}]}}),
    }[r.url.host])
    assert W.search("tavily", "q", ["a.com"], 3, t)[0].snippet == "c"
    assert W.search("serper", "q", ["a.com"], 3, t)[0].url == "https://s.com"
    assert W.search("brave", "q", [], 3, t)[0].title == "B"


def test_results_are_cached():
    log: list = []
    args = dict(provider="jina", domains=[], n=4, read_pages=0)
    tr = jina_transport(log)
    W.research("Magizhchi Nagar", "Karanai", "Chengalpattu", "", transport=tr, **args)
    n = len(log)
    # transport-injected calls bypass the cache by design; the real path caches (checked via the cache dict)
    W._cache[("jina", "magizhchi nagar", "karanai", "chengalpattu", "", 4, 0)] = (time.time(), [W.Hit("c", "https://c.com", "cached")])
    assert W.research("Magizhchi Nagar", "Karanai", "Chengalpattu", "", **args)[0].snippet == "cached" and len(log) == n


def test_jina_no_results_is_an_empty_list_not_an_error():
    nothing = httpx.MockTransport(lambda r: httpx.Response(
        422, json={"data": None, "code": 422, "name": "AssertionFailureError", "message": 'No search results available for query "Plot near X"'}))
    assert W.search_jina('"Plot near X" plots', [], 5, nothing) == []
    assert W.research("Plot near X", "", "", "", provider="jina", domains=[], n=4, read_pages=0, transport=nothing) == []  # no exception
    broken = httpx.MockTransport(lambda r: httpx.Response(401, text="bad key"))
    with pytest.raises(W.SearchError):  # a real failure (bad key) is still reported
        W.search_jina("q", [], 5, broken)


def test_registration_wording_is_not_part_of_the_name_websites_use():
    for full, plain in {"METRO OMR CASTLE CITY NEW EXTENSION, PHASE IX": "METRO OMR CASTLE CITY", "Hub 6 Sector - J": "Hub 6", "NAMMAZHVAR THOTTAM - II": "NAMMAZHVAR THOTTAM",
                        "SAIRAM NAGAR EXTENSION 3": "SAIRAM NAGAR", "S&P PARK SQUARE": "S&P PARK SQUARE", "Infinity Town": "Infinity Town", "Phase 2": "Phase 2"}.items():
        assert W.plain_name(full) == plain
    assert [W.clean_place(x) for x in ('Thaiyur "B"', "Thaiyur- B", "Thayur-B", "Karanai")] == ["Thaiyur", "Thaiyur", "Thayur", "Karanai"]


def test_a_common_word_alone_does_not_make_a_page_relevant():
    H = lambda t, s="": W.Hit(t, "https://a.com", s)
    assert W.is_relevant(H("S and P Park Square plots"), "S&P PARK SQUARE", "Kayar")
    assert not W.is_relevant(H("Plots 1200 square feet in Tambaram"), "S&P PARK SQUARE", "Kayar")
    assert W.is_relevant(H("Capital city Kattur Road"), "CAPITAL CITY", "Kattur") and not W.is_relevant(H("Capital gains tax"), "CAPITAL CITY", "Kattur")
    assert W.is_relevant(H("Resale Plots in Metro OMR Castle City"), "METRO OMR CASTLE CITY NEW EXTENSION, PHASE IX", "Venbedu")


def test_the_rera_mirror_cannot_crowd_out_the_property_sites():
    data = [{"title": f"CAPITAL CITY {i}", "url": f"https://verified.realestate/{i}", "description": "Kattur"} for i in range(9)] + [
        {"title": "Capital City Kattur", "url": "https://chennaiproperties.com/x", "description": "Rate per Sqft \u20b92,450"}]
    t = httpx.MockTransport(lambda r: httpx.Response(200, json={"data": data}))
    hits = W.research("CAPITAL CITY", "Kattur", "Chengalpattu", "", provider="jina", domains=[], n=4, read_pages=0, transport=t)
    assert [h.host for h in hits].count("verified.realestate") == 2 and "chennaiproperties.com" in [h.host for h in hits]
