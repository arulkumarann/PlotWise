"""What websites ask for plots around a place: real listings (99acres, MagicBricks, NoBroker, Housing ...), each with its link.

Why this exists: the price written in a sale deed is usually the government guideline value, not what a buyer pays. So the price a land
is judged by comes only from here, never from Encumbrance Certificates.

Search and page reading go through websearch.py. Gemini only copies each listing's own words (price, size, place); the per-sqft
arithmetic, the unit conversion and every rejection below are plain code.
"""
from __future__ import annotations

import concurrent.futures as cf
import re
import statistics
import threading
import time
from typing import Any, Callable

from . import plain, websearch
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


WIDER_KM = 10.0  # when the nearest villages have too few adverts, the next ones up to here are read too


def places_near(layouts: list[Any], limit: int = 3, skip: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The villages of the nearest layouts (their names come from TNRERA), nearest first: where to look for prices.
    `skip`: villages already read."""
    out: list[dict[str, Any]] = []
    done = {p["village"].lower() for p in skip or []}
    for l in sorted((x for x in layouts if x.village), key=lambda x: (x.distance_km is None, x.distance_km or 0)):
        v = re.sub(r"\s*[\"'‘’“”]\s*[A-Za-z]\s*[\"'‘’“”]\s*$", "", re.sub(r"^(?:.*\s)?of\s+|\s+(?:town|village)$", "", websearch.clean_place(l.village), flags=re.I))  # "Sriperumbudur ‘C’" is a part of Sriperumbudur, 'C of Hosur Town' is Hosur
        if v and v.lower() not in done and not re.match(r"(?:block|ward|t\.?s\.?)\b", v, re.I):
            done.add(v.lower())
            out.append({"village": v, "taluk": l.taluk or "", "district": l.district or "", "km": l.distance_km})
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


def find_pages(places: list[dict[str, str]], provider: str, read_pages: int = 6, failed: list[Exception] | None = None) -> list[websearch.Hit]:
    """Search each place and read the most useful pages. Only 'every search failed' raises; a part that failed is added to `failed`,
    so that few adverts are not taken for 'nothing is for sale here'."""
    failed = failed if failed is not None else []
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
    done, _ = cf.wait(futs, timeout=websearch.waits(provider)[0])
    ex.shutdown(wait=False, cancel_futures=True)
    for f in futs:
        if f in done:
            try:
                found.append(f.result())
            except Exception as e:  # noqa: BLE001
                errors.append(str(e)[:120])
    if jobs and not found:
        raise websearch.SearchError(errors[0] if errors else "the search did not answer in time")
    failed += [websearch.SearchError(e) for e in errors]
    seen: set[str] = set()
    hits: list[websearch.Hit] = []
    for rank in range(8):  # take turns, so each place and search is represented
        for r in found:
            if rank < len(r) and r[rank].url not in seen and "guideline" not in r[rank].title.lower():
                seen.add(r[rank].url)
                hits.append(r[rank])
    hits = hits[:24]
    if websearch.can_read(provider) and read_pages > 0:
        targets = [h for h in hits if not any(h.host.endswith(b) for b in websearch.NO_READ)][:read_pages]
        ex = cf.ThreadPoolExecutor(max_workers=max(1, len(targets)))
        fut = {ex.submit(websearch.read, provider, h.url): h for h in targets}
        done, _ = cf.wait(list(fut), timeout=max(SITE_WAIT_S, websearch.waits(provider)[1]))
        ex.shutdown(wait=False, cancel_futures=True)
        for f in done:
            try:
                text = f.result()
            except websearch.SearchError as e:
                failed.append(e)
                continue
            except Exception:  # noqa: BLE001
                continue
            if len(text) > 400:
                fut[f].snippet += "\n" + _prices_only(text)
    return hits


def _in_place(place: str, places: list[dict[str, str]]) -> bool:
    t = re.sub(r"[^a-z]", "", (place or "").lower())
    names = {re.sub(r"[^a-z]", "", x.lower()) for p in places for x in (p["village"], p["taluk"])}
    return bool(t) and any(len(n) > 3 and n in t for n in names)


def one_price(x: dict[str, Any]) -> tuple[float, float | None, float | None] | None:
    """(per sqft, plot size, total) of one copied advert: total / size when both are written, else the printed price per sqft.
    None when it cannot be a plot price."""
    sqft = extent_to_sqft(x.get("size"), x.get("size_unit") or "sqft") if x.get("size") else None
    total = amount_to_inr(x.get("price"), x.get("price_scale") or "rupee")
    try:
        printed = float(x.get("per_sqft") or 0) or None
    except (TypeError, ValueError):
        printed = None
    if sqft and not MIN_PLOT <= sqft <= MAX_PLOT:
        return None
    worked = total / sqft if total and sqft else None
    if worked and printed and not 0.75 <= worked / printed <= 1.33:
        return None  # the numbers do not belong to one advertisement
    ppsf = worked or printed
    return (ppsf, sqft, total) if ppsf and 200 <= ppsf <= 50000 else None


def layout_prices(raw: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    """The usual price of one development from its own adverts: a range ('2450-2800') with the page it is best seen on.
    A figure far from the others (a wrong page, a typo) is dropped."""
    got: list[tuple[int, dict[str, Any]]] = []
    seen: set[tuple] = set()
    for x in raw or []:
        p = one_price(x) if (x.get("kind") or "asking") == kind else None
        key = (round(p[0]), round(p[1] or 0)) if p else None
        if p and key not in seen:
            seen.add(key)
            got.append((round(p[0]), x))
    if not got:
        return None
    mid = statistics.median(v for v, _ in got)
    got = sorted(((v, x) for v, x in got if mid * 0.6 <= v <= mid * 1.6), key=lambda g: g[0])
    if not got:
        return None  # two figures that contradict each other: neither can be trusted
    v = [g[0] for g in got]
    lo, hi = (v[0], v[-1]) if len(v) < 5 else (v[len(v) // 4], v[-1 - len(v) // 4])  # with many adverts, the middle half
    mid = statistics.median(v)
    best = min(got, key=lambda g: abs(g[0] - mid))[1]
    return {"text": str(lo) if lo == hi else f"{lo}-{hi}", "mid": round(mid), "n": len(v), "url": best.get("url", ""),
            "sites": sorted({x.get("site", "") for _, x in got if x.get("site")})}


def clean(raw: Any, hits: list[websearch.Hit], places: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Gemini's copies -> usable listings. The price per sqft is total / size when both are written, else the printed one."""
    out: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    per_site: dict[str, int] = {}
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("page"), int) or not 1 <= x["page"] <= len(hits) or not _in_place(str(x.get("place") or ""), places):
            continue
        h = hits[x["page"] - 1]
        got = one_price(x)
        if got is None:
            continue
        ppsf, sqft, total = got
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
    """Listings and their middle price for these places. Raises SearchError / GeminiError; an empty result is a normal answer.
    "error" says why a part of the pages could not be read, if so."""
    from . import gemini

    failed: list[Exception] = []
    hits = pages if pages is not None else find_pages(places, provider, read_pages, failed)
    said = {"places": [p["village"] for p in places], **({"error": plain.web(failed[0])} if failed else {})}
    if not hits:
        return {**summarise([]), **said}
    names = ", ".join(dict.fromkeys(x for p in places for x in (p["village"], p["taluk"]) if x))
    ev = "\n\n".join(f"[{i}] {h.title}\nSITE: {h.host}\n{h.snippet[:9500]}" for i, h in enumerate(hits, 1))
    if ask is None:
        def ask(prompt: str, m: str) -> Any:
            text, _ = gemini._generate(prompt, m, search=False, json_mode=True, temperature=0.0)
            return gemini.extract_json(text)
    raw = ask(PROMPT.format(places=names) + ev[:60000], model)
    return {**summarise(clean(raw, hits, places)), **said}


def widen(near: dict[str, Any], more: dict[str, Any], further: list[dict[str, Any]]) -> dict[str, Any]:
    """The result for the nearest villages together with the one for villages further out."""
    out, seen = [], set()
    for x in [*near["listings"], *more["listings"]]:
        key = (x["ppsf"], x["sqft"])
        if key not in seen:
            seen.add(key)
            out.append(x)
    error = near.get("error") or more.get("error")
    return {**summarise(out), "places": [*near["places"], *more["places"]], "wider": [{"village": p["village"], "km": p.get("km")} for p in further],
            **({"error": error} if error else {})}


# ------------------------------------------------------------------ the price of one development (Current / Launch BSP)
DEV_PROMPT = """Below are numbered web pages about the plotted development "{name}" near {near}, Tamil Nadu{maker}.
List EVERY price they print for plots in {name}: any phase, sector or extension of it counts, and so do other spellings of the name.

Skip: other projects on the same page, average rates of the whole locality, government guideline values, villas, houses and flats.
Copy what is written. Do not calculate or guess. Use null for anything not written.

Return ONLY a JSON array (up to 40 items):
[{{"page": number, "kind": "asking"|"launch", "per_sqft": number|null, "price": number|null, "price_scale": "rupee"|"thousand"|"lakh"|"crore"|null,
  "size": number|null, "size_unit": "sqft"|"sqyd"|"sqm"|null}}]
"launch" = a launch or pre-launch offer; everything else, new or resale, is "asking". A price per sq. yard is not per_sqft.
Give price and size together only when they belong to the same plot. For a range like "20.46 - 53.04 lakh, 835 - 2165 sqft" pair the first with the first and the last with the last.

PAGES:
"""
_dev_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_dev_locks: dict[tuple[str, str], threading.Lock] = {}
_dev_guard = threading.Lock()


def _dev_pages(name: str, near: str, village: str, provider: str, read_pages: int) -> list[websearch.Hit]:
    jobs: list[tuple[str, list[str]]] = [(f"{name} {near} plots price per sqft", []), (f"{name} {near} plot for sale", [])]
    if websearch.one_site(provider):
        jobs += [(f"{name} {near} plots", ["99acres.com"]), (f"{name} {near} plot", ["magicbricks.com"])]
    found, errors = [], []
    ex = cf.ThreadPoolExecutor(max_workers=len(jobs))
    futs = [ex.submit(websearch.search, provider, q, d, 8) for q, d in jobs]
    done, _ = cf.wait(futs, timeout=websearch.waits(provider)[0])
    ex.shutdown(wait=False, cancel_futures=True)
    for f in futs:
        if f in done:
            try:
                found.append(f.result())
            except Exception as e:  # noqa: BLE001
                errors.append(str(e)[:120])
    if not found and errors:
        raise websearch.SearchError(errors[0])
    hits, seen = [], set()
    for rank in range(8):
        for r in found:
            h = r[rank] if rank < len(r) else None
            if h and h.url not in seen and h.host != websearch.VERIFIED_SITE and websearch.is_relevant(h, name, village):  # that site prints only guideline values
                seen.add(h.url)
                hits.append(h)
    hits = sorted(hits, key=lambda h: 0 if websearch._MONEY.search(h.snippet) else 1)[:16]
    if websearch.can_read(provider) and read_pages > 0:
        targets = [h for h in hits if not any(h.host.endswith(b) for b in websearch.NO_READ)][:read_pages]
        ex = cf.ThreadPoolExecutor(max_workers=max(1, len(targets)))
        fut = {ex.submit(websearch.read, provider, h.url): h for h in targets}
        done, _ = cf.wait(list(fut), timeout=websearch.waits(provider)[1])
        ex.shutdown(wait=False, cancel_futures=True)
        for f in done:
            try:
                text = f.result()
            except Exception:  # noqa: BLE001
                continue
            if len(text) > 400:
                fut[f].snippet += "\n" + _prices_only(text, 6000)
    return hits


def development_prices(project: str, village: str, taluk: str, developer: str, provider: str, model: str, read_pages: int = 4, fresh: float = 0.0,
                       ask: Callable[[str, str], Any] | None = None, pages: list[websearch.Hit] | None = None) -> dict[str, Any]:
    """What websites ask for plots in this development: {"asking": {...}|None, "launch": {...}|None, "pages": n}. Phases of one development share
    the lookup (one search, one Gemini call), also when they are asked for at the same moment. "fresh" is a time: only a lookup made after it is reused."""
    from . import gemini

    name, place = websearch.plain_name(project), websearch.clean_place(village)
    key = (websearch._squash(name), place.lower())
    with _dev_guard:
        lock = _dev_locks.setdefault(key, threading.Lock())
    with lock:
        hit = _dev_cache.get(key)
        if hit and pages is None and (hit[0] > fresh if fresh else time.time() - hit[0] < websearch.CACHE_TTL_S):
            return hit[1]
        near = ", ".join(x for x in (place, taluk) if x) or "Chennai"
        hits = pages if pages is not None else _dev_pages(name, near.replace(",", ""), village, provider, read_pages)
        out: dict[str, Any] = {"asking": None, "launch": None, "pages": len(hits)}
        if hits:
            maker = f" (developer: {developer[:60]})" if developer else ""
            ev = "\n\n".join(f"[{i}] {h.title}\nSITE: {h.host}\n{h.snippet[:6800]}" for i, h in enumerate(hits, 1))
            prompt = DEV_PROMPT.format(name=name, near=near, maker=maker) + ev[:45000]
            if ask is None:
                text, _ = gemini._generate(prompt, model, search=False, json_mode=True, temperature=0.0)
                raw = gemini.extract_json(text)
            else:
                raw = ask(prompt, model)
            rows = [{**x, "url": hits[x["page"] - 1].url, "site": hits[x["page"] - 1].host} for x in (raw if isinstance(raw, list) else [])
                    if isinstance(x, dict) and isinstance(x.get("page"), int) and 1 <= x["page"] <= len(hits)]
            out.update(asking=layout_prices(rows, "asking"), launch=layout_prices(rows, "launch"))
        if pages is None:
            _dev_cache[key] = (time.time(), out)
        return out
