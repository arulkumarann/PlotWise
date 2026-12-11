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
