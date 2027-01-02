import time

import pytest

from app.services import gemini


def test_extract_json_handles_fences_and_chatter():
    assert gemini.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert gemini.extract_json('Sure! Here you go: {"a": [1, 2]} hope that helps') == {"a": [1, 2]}
    assert gemini.extract_json("[1, 2]") == [1, 2]
    with pytest.raises(gemini.GeminiError):
        gemini.extract_json("no json at all")


def test_lookup_falls_back_when_search_quota_is_exhausted(monkeypatch):
    calls = []

    def fake_generate(prompt, model, *, search, json_mode, temperature=0.1):
        calls.append(search)
        if search:
            raise gemini.GeminiError("Gemini call failed: 429 RESOURCE_EXHAUSTED")
        return '{"city": "Chennai", "micro_market": "Karanai", "confidence": 0.6}', []

    monkeypatch.setattr(gemini, "_generate", fake_generate)
    d = gemini.lookup_layout("Some Nagar", {}, "m", use_search=True)
    assert calls == [True, False]  # tried grounded first, then ungrounded
    assert d["_grounded"] is False and d["city"] == "Chennai"


def test_other_errors_are_not_swallowed(monkeypatch):
    def boom(*a, **k):
        raise gemini.GeminiError("Gemini call failed: 400 API key not valid")

    monkeypatch.setattr(gemini, "_generate", boom)
    with pytest.raises(gemini.GeminiError):
        gemini.lookup_layout("X", {}, "m", use_search=True)


def test_extraction_keeps_only_values_that_point_at_a_real_source(monkeypatch):
    from app.services.websearch import Hit

    hits = [Hit("MAGIZHCHI NAGAR RERA", "https://verified.realestate/a", "48 plots"), Hit("Blog", "https://blog.com/b", "x")]
    reply = ('{"total_plots": {"value": 48, "source": 1}, "launch_date": {"value": "2024-03-01", "source": 7},'
             ' "developer": {"value": "A Padmanaban", "source": 2}, "status": null, "conflicts": "page 2 says 50 plots"}')
    monkeypatch.setattr(gemini, "_generate", lambda *a, **k: (reply, []))
    out = gemini.extract_layout_facts("Magizhchi Nagar", {}, hits, "m")
    assert out["total_plots"] == {"value": 48, "url": "https://verified.realestate/a", "title": "MAGIZHCHI NAGAR RERA"}
    assert "launch_date" not in out  # source number 7 does not exist: dropped, never guessed
    assert out["developer"]["url"] == "https://blog.com/b"
    assert out["_conflicts"].startswith("page 2")
    assert gemini.extract_layout_facts("X", {}, [], "m") == {}  # no evidence, no call


def test_grounding_circuit_breaker_skips_the_search_call(monkeypatch):
    calls = []

    def fake(prompt, model, *, search, json_mode, temperature=0.1):
        calls.append(search)
        return '{"city": "Chennai", "confidence": 0.5}', []

    monkeypatch.setattr(gemini, "_generate", fake)
    monkeypatch.setattr(gemini, "_GROUNDING_BLOCKED_UNTIL", time.time() + 600)
    assert gemini.grounding_status() == "quota"
    d = gemini.lookup_layout("X Nagar", {}, "m", use_search=True)
    assert calls == [False] and d["_grounded"] is False  # went straight to the ungrounded call, no wasted retries


def test_extraction_prompt_forbids_guideline_values_and_gives_pages_room(monkeypatch):
    from app.services.websearch import Hit

    seen = {}
    monkeypatch.setattr(gemini, "_generate", lambda prompt, *a, **k: (seen.setdefault("p", prompt), ("{}", []))[1])
    hits = [Hit("RERA page", "https://verified.realestate/a", "x" * 8000 + " PLOTTABLE-AREA-LINE")]
    gemini.extract_layout_facts("Magizhchi Nagar", {}, hits, "m")
    assert "guideline value" in seen["p"].lower() and "NOT a market price" in seen["p"]
    assert "PLOTTABLE-AREA-LINE" in seen["p"]  # facts far down a long page are not cut off


def test_lookup_records_whether_search_was_wanted(monkeypatch):
    monkeypatch.setattr(gemini, "_generate", lambda *a, **k: ('{"city": "Chennai"}', []))
    assert gemini.lookup_layout("A", {}, "m", use_search=False)["_search_wanted"] is False
    assert gemini.lookup_layout("A", {}, "m", use_search=False)["_grounded"] is False


# ------------------------------------------------------------------ the shared client (a real server failure: "the client has been closed")
def _fake_sdk(monkeypatch, made, fail_first=False):
    import types

    from google import genai

    class Api:
        closed = False

    class Models:
        def __init__(self, api):
            self.api = api

        def generate_content(self, **kw):
            if self.api.closed or (fail_first and len(made) == 1 and not made[0].get("served")):
                made[-1]["served"] = True
                raise RuntimeError("Cannot send a request, as the client has been closed.")
            made[-1]["served"] = True
            return types.SimpleNamespace(text='{"ok": true}', candidates=[])

    class Client:  # like google-genai: the Models object keeps only the shared api, and dropping the Client closes that api
        def __init__(self, api_key, http_options=None):
            made.append({"key": api_key, "timeout": getattr(http_options, "timeout", None)})
            self._api = Api()
            self.models = Models(self._api)

        def __del__(self):
            self._api.closed = True

    monkeypatch.setattr(genai, "Client", Client)
    return Client


def test_a_client_that_is_dropped_straight_away_is_what_broke_every_call(monkeypatch):
    made: list = []
    Client = _fake_sdk(monkeypatch, made)
    with pytest.raises(RuntimeError, match="client has been closed"):
        Client("k").models.generate_content()  # the old way: the Client is gone before the call is sent


def test_one_shared_client_serves_every_call(monkeypatch):
    from app.config import env

    made: list = []
    _fake_sdk(monkeypatch, made)
    monkeypatch.setattr(env(), "gemini_api_key", "AIzaSyFAKE0000000000000000000000000")
    gemini._clients.clear()
    for _ in range(4):
        text, _src = gemini._generate("p", "m", search=False, json_mode=True)
        assert text == '{"ok": true}'
    assert len(made) == 1 and made[0]["timeout"] == gemini.TIMEOUT_S * 1000  # built once, kept alive, reused; a lost connection ends


def test_a_dead_client_is_replaced_and_the_call_tried_again(monkeypatch):
    from app.config import env

    made: list = []
    _fake_sdk(monkeypatch, made, fail_first=True)
    monkeypatch.setattr(env(), "gemini_api_key", "AIzaSyFAKE0000000000000000000000000")
    gemini._clients.clear()
    text, _src = gemini._generate("p", "m", search=False, json_mode=True)
    assert text == '{"ok": true}' and len(made) == 2  # the closed one was dropped, a new one served the retry


def test_the_wait_google_asks_for_is_respected():
    minute = "429 RESOURCE_EXHAUSTED. Please retry in 23.4s. 'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel', 'retryDelay': '23s'"
    assert gemini._wait_for(minute, 0) == 24.4
    assert gemini._wait_for("{'retryDelay': '31s'}", 0) == 32
    assert gemini._wait_for("503 overloaded", 1) == 4
    assert gemini._wait_for("429 'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier' Please retry in 9s", 0) is None  # waiting cannot help


def test_the_thoughts_of_the_model_are_not_part_of_its_answer():
    from types import SimpleNamespace as N

    parts = [N(text="I should answer in JSON", thought=True), N(text='{"a":', thought=None), N(text=None, thought_signature=b"x"), N(text=" 1}", thought=False)]
    assert gemini._text(N(candidates=[N(content=N(parts=parts))], text="unused")) == '{"a": 1}'
    assert gemini._text(N(candidates=[], text="plain")) == "plain" and gemini._text(N(candidates=[N(content=None)], text=None)) == ""


def test_a_lost_connection_is_tried_only_once_more(monkeypatch):
    calls = []

    class Models:
        def generate_content(self, **kw):
            calls.append(1)
            raise RuntimeError("The read operation timed out")
    monkeypatch.setattr(gemini, "_client", lambda: type("C", (), {"models": Models()})())
    with pytest.raises(gemini.GeminiError):
        gemini._generate("p", "m", search=False, json_mode=True)
    assert len(calls) == 2
