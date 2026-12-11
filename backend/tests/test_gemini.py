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
