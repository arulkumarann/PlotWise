"""What websites ask for plots around a place: real listings (99acres, MagicBricks, NoBroker, Housing ...), each with its link.

Why this exists: the price written in a sale deed is usually the government guideline value, not what a buyer pays, so prices taken
only from Encumbrance Certificates make every land look overpriced.

Search and page reading go through websearch.py. Gemini only copies each listing's own words (price, size, place); the per-sqft
arithmetic, the unit conversion and every rejection below are plain code.
"""
from __future__ import annotations

import concurrent.futures as cf
import re
import statistics
from typing import Any, Callable

from . import websearch
from .lead_fields import amount_to_inr, extent_to_sqft

PER_SITE = 8  # one busy page must not decide the price alone
MIN_PLOT, MAX_PLOT = 300, 12000  # sqft: a house plot. Bigger pieces are land, not plots
SITE_WAIT_S = 20

PROMPT = """Below are numbered web pages from property sites. List every advertisement for a residential PLOT (vacant house site) that is for sale in one of these places: {places}.

Copy what the page says. Do not calculate, convert or guess. Use null for anything not written.
Skip: flats, villas, houses, farm land sold by the acre, rentals, guideline values, 'average price' or 'price range' statistics, and plots in other places.

Return ONLY a JSON array (up to 40 items):
[{{"page": number, "place": "the locality as written", "size": number|null, "size_unit": "sqft"|"sqyd"|"sqm"|"cent"|"ground"|null,
  "price": number|null, "price_scale": "rupee"|"thousand"|"lakh"|"crore"|null, "per_sqft": number|null}}]
"per_sqft" only when the page itself prints a price per sq.ft for that advertisement (a price per sq. yard is not per sqft: leave it null).

PAGES:
"""


def places_near(layouts: list[Any], extra: str = "", limit: int = 3) -> list[dict[str, str]]:
    """The villages of the nearest layouts (their names come from TNRERA), nearest first: where to look for prices."""
    out: list[dict[str, str]] = []
    for l in sorted((x for x in layouts if x.village), key=lambda x: (x.distance_km is None, x.distance_km or 0)):
        if not any(o["village"].lower() == l.village.lower() for o in out):
            out.append({"village": l.village, "taluk": l.taluk or "", "district": l.district or ""})
        if len(out) >= limit:
            break
    return out


def _prices_only(text: str, limit: int = 9000) -> str:
    """The lines of a page around rupee amounts and sizes (a listing page is mostly menus and adverts)."""
    if len(text) <= limit:
        return text
    lines = [re.sub(r"\(https?://[^)]*\)|!\[[^\]]*\]", "", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    keep: set[int] = set()
    for i, ln in enumerate(lines):
        if re.search(r"₹|\brs\.?\s?\d|sq\.?\s?(?:ft|yard|yd)|sqft|\blac\b|lakh", ln, re.I):
            keep.update(range(max(0, i - 2), min(len(lines), i + 2)))
    out, size = [], 0
    for i in sorted(keep):
        if size + len(lines[i]) > limit:
            break
        out.append(lines[i][:300])
        size += len(lines[i]) + 1
    return "\n".join(out)


def find_pages(places: list[dict[str, str]], provider: str, read_pages: int = 6) -> list[websearch.Hit]:
    """Search each place and read the most useful pages. Partial failures are fine; only 'every search failed' raises."""
    jobs = []
    for p in places:
        where = " ".join(x for x in (p["village"], p["taluk"]) if x)
        jobs.append((f"plots for sale in {where} price per sqft", []))
    if places:
        first = " ".join(x for x in (places[0]["village"], places[0]["taluk"]) if x)
        jobs.append((f"{first} DTCP approved plot for sale lakhs sqft", []))
        jobs.append((f"{first} plot for sale", ["magicbricks.com"]))
    found: list[websearch.Hit] = []
    errors: list[str] = []
    ex = cf.ThreadPoolExecutor(max_workers=max(1, len(jobs)))
    futs = [ex.submit(websearch.search, provider, q, d, 8) for q, d in jobs]
    done, _ = cf.wait(futs, timeout=websearch.SERP_WAIT_S)
    ex.shutdown(wait=False, cancel_futures=True)
    for f in futs:
        if f in done:
            try:
                found.append(f.result())
            except Exception as e:  # noqa: BLE001
                errors.append(str(e)[:120])
    if not found and errors:
        raise websearch.SearchError(errors[0])
    seen: set[str] = set()
    hits: list[websearch.Hit] = []
    for rank in range(8):  # take turns, so each place and search is represented
        for r in found:
            if rank < len(r) and r[rank].url not in seen and "guideline" not in r[rank].title.lower():
                seen.add(r[rank].url)
                hits.append(r[rank])
    hits = hits[:24]
    if provider == "jina" and read_pages > 0:
        targets = [h for h in hits if not any(h.host.endswith(b) for b in websearch.NO_READ)][:read_pages]
        ex = cf.ThreadPoolExecutor(max_workers=max(1, len(targets)))
        fut = {ex.submit(websearch.read_jina, h.url): h for h in targets}
        done, _ = cf.wait(list(fut), timeout=SITE_WAIT_S)
        ex.shutdown(wait=False, cancel_futures=True)
        for f in done:
            try:
                text = f.result()
            except Exception:  # noqa: BLE001
                continue
            if len(text) > 400:
                fut[f].snippet += "\n" + _prices_only(text)
    return hits


def _in_place(place: str, places: list[dict[str, str]]) -> bool:
    t = re.sub(r"[^a-z]", "", (place or "").lower())
    names = {re.sub(r"[^a-z]", "", x.lower()) for p in places for x in (p["village"], p["taluk"])}
    return bool(t) and any(len(n) > 3 and n in t for n in names)


def clean(raw: Any, hits: list[websearch.Hit], places: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Gemini's copies -> usable listings. The price per sqft is total / size when both are written, else the printed one."""
    out: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    per_site: dict[str, int] = {}
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("page"), int) or not 1 <= x["page"] <= len(hits) or not _in_place(str(x.get("place") or ""), places):
            continue
        h = hits[x["page"] - 1]
        sqft = extent_to_sqft(x.get("size"), x.get("size_unit") or "sqft") if x.get("size") else None
        total = amount_to_inr(x.get("price"), x.get("price_scale") or "rupee")
        try:
            printed = float(x.get("per_sqft") or 0) or None
        except (TypeError, ValueError):
            printed = None
        if sqft and not MIN_PLOT <= sqft <= MAX_PLOT:
            continue
        worked = total / sqft if total and sqft else None
        if worked and printed and not 0.75 <= worked / printed <= 1.33:
            continue  # the numbers do not belong to one advertisement
        ppsf = worked or printed
        if not ppsf or not 200 <= ppsf <= 50000:
            continue
        key = (round(ppsf), round(sqft or 0))
        if key in seen or per_site.get(h.host, 0) >= PER_SITE:
            continue  # the same advert on several pages, or one site drowning the others
        seen.add(key)
        per_site[h.host] = per_site.get(h.host, 0) + 1
        out.append({"ppsf": round(ppsf), "sqft": round(sqft) if sqft else None, "total": round(total) if total else None,
                    "place": str(x.get("place"))[:60], "site": h.host, "url": h.url})
    return out


def summarise(listings: list[dict[str, Any]]) -> dict[str, Any]:
    v = sorted(l["ppsf"] for l in listings)
    return {"median": round(statistics.median(v)) if v else None, "low": v[0] if v else None, "high": v[-1] if v else None, "n": len(v),
            "sites": sorted({l["site"] for l in listings}), "listings": sorted(listings, key=lambda l: l["ppsf"])}


def research(places: list[dict[str, str]], provider: str, model: str, read_pages: int = 6,
             ask: Callable[[str, str], Any] | None = None, pages: list[websearch.Hit] | None = None) -> dict[str, Any]:
    """Listings and their middle price for these places. Raises SearchError / GeminiError; an empty result is a normal answer."""
    from . import gemini

    hits = pages if pages is not None else find_pages(places, provider, read_pages)
    if not hits:
        return {**summarise([]), "places": [p["village"] for p in places]}
    names = ", ".join(dict.fromkeys(x for p in places for x in (p["village"], p["taluk"]) if x))
    ev = "\n\n".join(f"[{i}] {h.title}\nSITE: {h.host}\n{h.snippet[:9500]}" for i, h in enumerate(hits, 1))
    if ask is None:
        def ask(prompt: str, m: str) -> Any:
            text, _ = gemini._generate(prompt, m, search=False, json_mode=True, temperature=0.0)
            return gemini.extract_json(text)
    raw = ask(PROMPT.format(places=names) + ev[:60000], model)
    return {**summarise(clean(raw, hits, places)), "places": [p["village"] for p in places]}
