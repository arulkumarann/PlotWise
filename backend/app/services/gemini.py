"""Gemini helpers: grounded layout lookup, nearby-layout suggestions, Tamil -> English names."""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from ..config import env
from . import plain

TIMEOUT_S = 300  # gemini-helium needs up to two minutes for a chat with many lands; without a limit a lost connection would hold a lead up for ever
_sem = threading.BoundedSemaphore(3)  # be polite to the API / free-tier limits
_GROUNDING_BLOCKED_UNTIL = 0.0  # when Google-Search grounding hits its quota, stop trying for a while (retrying is pointless)
_GROUNDING_PAUSE_S = 30 * 60


def grounding_status() -> str:
    return "quota" if time.time() < _GROUNDING_BLOCKED_UNTIL else "ok"


def _is_quota(msg: str) -> bool:
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg


class GeminiError(RuntimeError):
    """`why`: the reason in plain words, worked out from Google's whole answer before it is cut short."""

    def __init__(self, message: str, why: str = "") -> None:
        super().__init__(message)
        self.why = why or plain.gemini(message)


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


_clients: dict[str, Any] = {}
_clients_lock = threading.Lock()


def _client():
    """One Gemini client, kept alive and shared. (A client made fresh for each call and dropped at once gets CLOSED by the newer
    google-genai library when it is garbage collected, which made every call fail with 'the client has been closed'.)"""
    from google import genai
    from google.genai import types

    key = env().gemini_api_key
    if not key:
        raise GeminiError("GEMINI_API_KEY is not set")
    with _clients_lock:
        c = _clients.get(key)
        if c is None:
            c = _clients[key] = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000))
        return c


def _wait_for(msg: str, attempt: int) -> float | None:
    """Seconds to wait before trying again. Google says how long when the per-minute limit is reached; None = waiting will not help."""
    if "perday" in msg.replace(" ", "").replace("_", "").lower():
        return None  # the day's quota is used up
    m = re.search(r"retry in ([\d.]+)\s*s|retryDelay\W+([\d.]+)s", msg, re.I)
    told = float(m.group(1) or m.group(2)) if m else 0.0
    return max(2 * (attempt + 1), min(told + 1, 65)) if told <= 90 else None


def _text(resp: Any) -> str:
    """The answer without the model's own thoughts. (`resp.text` says the same but writes a warning to the log for every call of a model that thinks.)"""
    try:
        parts = resp.candidates[0].content.parts
        return "".join(p.text for p in parts if isinstance(p.text, str) and not getattr(p, "thought", None))
    except (AttributeError, IndexError, TypeError):
        return resp.text or ""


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
            client = _client()  # held in a variable for the whole call
            with _sem:
                resp = client.models.generate_content(model=model, contents=prompt, config=cfg)
            text = _text(resp)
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
            if "client has been closed" in msg:  # never reuse a dead client: build a new one for the next try
                with _clients_lock:
                    _clients.clear()
                if attempt < 3:
                    continue
            if search and _is_quota(str(e)):
                global _GROUNDING_BLOCKED_UNTIL
                _GROUNDING_BLOCKED_UNTIL = time.time() + _GROUNDING_PAUSE_S
                break  # a search quota will not clear in a few seconds
            if "timed out" in msg or "timeout" in msg:
                if attempt == 0:
                    continue  # once more, not three times: each try can take five minutes
                break
            if any(s in msg for s in ("429", "503", "overloaded", "unavailable", "rate")) and attempt < 3:
                wait = _wait_for(str(e), attempt)
                if wait is None:
                    break
                time.sleep(wait)
                continue
            break
    raise GeminiError(f"Gemini call failed: {str(last)[:200]}", plain.gemini(str(last)))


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
    wanted = use_search  # the Settings switch; a failed search is only worth a warning when it was wanted
    use_search = use_search and grounding_status() == "ok"
    grounded = use_search
    try:
        text, sources = _generate(prompt, model, search=use_search, json_mode=not use_search)
    except GeminiError as e:
        if use_search and _is_quota(str(e)):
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
    data["_search_wanted"] = wanted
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


EXTRACT_KEYS = ("total_plots", "launch_date", "completion_date", "launch_price_per_sqft", "current_price_per_sqft",
                "unit_size_range", "plottable_area_sqm", "total_extent_sqm", "launched_sqft", "survey_numbers", "developer", "status", "village")


def extract_layout_facts(name: str, hints: dict[str, Any], hits: list[Any], model: str) -> dict[str, Any]:
    """Read facts about ONE layout out of search results. Every value must come from a numbered source."""
    if not hits:
        return {}
    # the best pages (read in full) get generous room: key facts such as areas sit far down a RERA page
    ev = "\n\n".join(f"[{i}] {h.title}\nURL: {h.url}\n{h.snippet[: (9500 if i <= 3 else 700)]}" for i, h in enumerate(hits, 1))
    hint_txt = "; ".join(f"{k}: {v}" for k, v in hints.items() if v) or "none"
    prompt = (
        f"You extract facts about the plotted layout named {name!r} in Tamil Nadu, India. Known hints: {hint_txt}.\n"
        "Below are numbered web search results. Use ONLY them. A fact counts only if the source clearly refers to THIS layout "
        "(same name and area), not a similarly named one. Never guess or compute.\n\n"
        f"{ev}\n\n"
        "Return ONLY a JSON object. For each key give {\"value\": ..., \"source\": <number of the result it came from>} or null:\n"
        "total_plots (integer: total plots/units in the project), launch_date (YYYY-MM-DD, or YYYY-MM if only month and year are given; "
        "only if the page states when it was launched/started/registered), completion_date, launch_price_per_sqft (INR number), "
        "current_price_per_sqft (INR number or range string like '4500-5000'), unit_size_range (e.g. '600 - 2400' sqft), "
        "plottable_area_sqm (saleable/plottable area in square metres), total_extent_sqm (total layout area in square metres), "
        "launched_sqft (area in sqft, only if stated in sqft), survey_numbers (array of strings exactly as listed, e.g. ['199/1A2','199/1B2']), "
        "developer, status (Available / Sold out / Under development / Completed), village.\n"
        "A RERA registration date is NOT a launch date unless the page calls it the launch; prefer pages that say launched/started/pre-launch.\n"
        "A 'guideline value' (government registration rate, e.g. 'Guideline Value: Rs 825/sq.ft') is NOT a market price: never put it in any price field. "
        "Price fields come only from developer/listing/asking prices for THIS layout; a total price for a plot must be divided by its sqft only if both are stated.\n"
        "Add a top-level key \"conflicts\": a short string if sources disagree on plots or dates, else null."
    )
    text, _ = _generate(prompt, model, search=False, json_mode=True, temperature=0.0)
    data = extract_json(text)
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    for k in EXTRACT_KEYS:
        v = data.get(k)
        if isinstance(v, dict) and v.get("value") not in (None, "", "null"):
            idx = v.get("source")
            hit = hits[idx - 1] if isinstance(idx, int) and 1 <= idx <= len(hits) else None
            if hit is not None:  # a value without a real source is dropped
                out[k] = {"value": v["value"], "url": hit.url, "title": hit.title}
    if data.get("conflicts"):
        out["_conflicts"] = str(data["conflicts"])[:300]
    return out
