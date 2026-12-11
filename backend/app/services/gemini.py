"""Gemini helpers: grounded layout lookup, nearby-layout suggestions, Tamil -> English names."""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from ..config import env

_sem = threading.BoundedSemaphore(3)  # be polite to the API / free-tier limits


class GeminiError(RuntimeError):
    pass


def extract_json(text: str) -> Any:
    """Pull the first JSON object/array out of a model reply (handles ``` fences and chatter)."""
    if not text:
        raise GeminiError("empty reply")
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        a, b = t.find(open_c), t.rfind(close_c)
        if a != -1 and b > a:
            try:
                return json.loads(t[a : b + 1])
            except json.JSONDecodeError:
                continue
    raise GeminiError("reply was not valid JSON")


def _client():
    from google import genai

    key = env().gemini_api_key
    if not key:
        raise GeminiError("GEMINI_API_KEY is not set")
    return genai.Client(api_key=key)


def _generate(prompt: str, model: str, *, search: bool, json_mode: bool, temperature: float = 0.1) -> tuple[str, list[dict[str, str]]]:
    from google.genai import types

    cfg_kwargs: dict[str, Any] = {"temperature": temperature}
    if search:
        cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    elif json_mode:
        cfg_kwargs["response_mime_type"] = "application/json"
    cfg = types.GenerateContentConfig(**cfg_kwargs)

    last: Exception | None = None
    for attempt in range(4):
        try:
            with _sem:
                resp = _client().models.generate_content(model=model, contents=prompt, config=cfg)
            text = resp.text or ""
            sources: list[dict[str, str]] = []
            try:
                gm = resp.candidates[0].grounding_metadata
                for ch in (gm.grounding_chunks or []) if gm else []:
                    if ch.web and ch.web.uri:
                        sources.append({"url": ch.web.uri, "title": ch.web.title or ""})
            except (AttributeError, IndexError, TypeError):
                pass
            return text, sources
        except Exception as e:  # noqa: BLE001 - SDK raises many types
            last = e
            msg = str(e).lower()
            if any(s in msg for s in ("429", "503", "overloaded", "unavailable", "rate")) and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            break
    raise GeminiError(f"Gemini call failed: {str(last)[:200]}")


# ---------------------------------------------------------------- public API
LAYOUT_FIELDS = (
    "developer, project_name, city, region, micro_market, village, taluk, district, survey_numbers (array of strings), "
    "launched_units (integer), launched_sqft (number), unit_size_range (string like '600 - 2400'), "
    "launch_bsp (INR per sqft number), current_bsp (string range like '4500-5000'), launch_date (YYYY-MM-DD), "
    "completion_date (YYYY-MM-DD), current_status (Available/Sold out/Completed/Under development), rera_no, "
    "lat (decimal), lon (decimal), confidence (0..1), notes"
)


def lookup_layout(name: str, hints: dict[str, Any], model: str, use_search: bool = True) -> dict[str, Any]:
    hint_txt = "; ".join(f"{k}: {v}" for k, v in hints.items() if v) or "none"
    prompt = (
        "You research plotted residential layouts in Tamil Nadu, India for a land-acquisition analyst.\n"
        f"Layout / project name: {name!r}. Known hints: {hint_txt}.\n"
        "Find reliable public facts (TNRERA, developer site, listing portals, news). "
        "Return ONLY one JSON object with these keys (use null when unknown, never guess):\n"
        f"{LAYOUT_FIELDS}.\n"
        "survey_numbers must list only base survey numbers/sub-divisions that you actually saw in a source."
    )
    grounded = use_search
    try:
        text, sources = _generate(prompt, model, search=use_search, json_mode=not use_search)
    except GeminiError as e:
        if use_search and ("429" in str(e) or "RESOURCE_EXHAUSTED" in str(e)):
            # web-search grounding quota used up: fall back to the model's own knowledge (flagged as ungrounded)
            grounded = False
            text, sources = _generate(prompt + "\nYou have no web access now: fill only what you know with high confidence.", model, search=False, json_mode=True)
        else:
            raise
    data = extract_json(text)
    if isinstance(data, list):
        data = data[0] if data else {}
    if not isinstance(data, dict):
        raise GeminiError("unexpected reply shape")
    data["_sources"] = sources
    data["_grounded"] = grounded
    return data


def suggest_layouts(area: str, lat: float | None, lon: float | None, radius_km: float, model: str) -> list[dict[str, Any]]:
    where = f"within {radius_km:g} km of {lat:.5f}, {lon:.5f}" if lat is not None and lon is not None else f"near {area}"
    prompt = (
        f"List up to 15 plotted/DTCP/RERA residential plot layouts {where} in Tamil Nadu, India ({area}). "
        "Return ONLY a JSON array of objects: {\"name\": str, \"developer\": str|null, \"village\": str|null, \"note\": str|null}. "
        "Only include layouts you found in a real source."
    )
    text, sources = _generate(prompt, model, search=True, json_mode=False)
    data = extract_json(text)
    if not isinstance(data, list):
        raise GeminiError("unexpected reply shape")
    out = [d for d in data if isinstance(d, dict) and d.get("name")]
    for d in out:
        d["_sources"] = sources[:3]
    return out


def transliterate(names: list[str], model: str) -> dict[str, str]:
    """Tamil -> English (Latin script) for person/organisation names. Order-independent mapping."""
    result: dict[str, str] = {}
    uniq = [n for n in dict.fromkeys(names) if n]
    for i in range(0, len(uniq), 40):
        batch = uniq[i : i + 40]
        prompt = (
            "Transliterate these Tamil names of people/organisations into English letters as they would be "
            "written in an Indian legal document (e.g. 'முகமது தாஹீர்' -> 'Mohamed Thahir'). Keep non-Tamil text as is. "
            "Return ONLY a JSON object mapping each input string exactly to its English form.\n"
            + json.dumps(batch, ensure_ascii=False)
        )
        text, _ = _generate(prompt, model, search=False, json_mode=True, temperature=0.0)
        data = extract_json(text)
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, str):
                    result[k] = v.strip()
    return result


def pick_candidate(context: str, options: list[str], model: str) -> int | None:
    """Ask Gemini to choose the best match; returns the option index or None."""
    prompt = (
        f"{context}\nOptions (0-based):\n" + "\n".join(f"{i}: {o}" for i, o in enumerate(options)) +
        "\nReturn ONLY JSON like {\"index\": 2, \"confidence\": 0.8}; use {\"index\": null} if none fits."
    )
    text, _ = _generate(prompt, model, search=False, json_mode=True, temperature=0.0)
    data = extract_json(text)
    idx = data.get("index") if isinstance(data, dict) else None
    return idx if isinstance(idx, int) and 0 <= idx < len(options) else None
