"""Plotted developments that property websites name in a village, for the ones that are not on TNRERA's list (others.py).

The searches ask for the village; Gemini only copies out the names with what the page says about them. Code then checks every name: it must
stand on the page, it must be a name and not "Plots in <village>", and its place must be a real village here."""
from __future__ import annotations

import concurrent.futures as cf
import re
from typing import Any, Callable

from . import websearch
from .lead_text import sound

READ_PAGES = 5
MAX_HITS = 36

PROMPT = """Below are numbered web pages and search results about plots for sale around {place}, Tamil Nadu, India.
List every NAMED plotted development (a layout of house plots with its own name, such as "Jains Adarsh Avenue Phase II" or "Senthil Garden") that lies in {village} or in a village right next to it.

Copy what the page says. Do not guess. Use null for anything not written on the page.
Skip: apartments, villas and houses; offers without a development's name ("Residential plot in {village}", "Plots for sale"); names of builders, websites, roads, schools, temples or villages; single plots in an ordinary street.

Return ONLY a JSON array:
[{{"name": "the development's own name, without the place, size or price", "village": "the locality as written", "developer": string|null, "plots": total number of plots in it|null,
  "survey_numbers": [strings]|null, "rera_no": string|null, "approval_no": "DTCP or CMDA approval number"|null, "year": year it was launched or approved|null, "pages": [page numbers that name it],
  "adverts": up to 5 plots for sale in it, each {{"page": number, "size": number|null, "size_unit": "sqft"|"sqyd"|"sqm"|"cent"|"ground"|null, "price": number|null, "price_scale": "rupee"|"thousand"|"lakh"|"crore"|null, "per_sqft": number|null}}}}]
"per_sqft" only when the page itself prints a price per sq.ft. Skip guideline values, averages of an area and prices of flats or villas.

PAGES:
"""

# words that say what it is or where it is, not what it is called
_COMMON = websearch.GENERIC | {"residential", "land", "lands", "site", "sites", "house", "villa", "for", "sale", "in", "at", "near", "dtcp", "cmda", "rera", "approved", "gated",
                               "community", "premium", "project", "projects", "property", "properties", "real", "promoters", "builders", "developers", "main", "road", "street",
                               "cross", "east", "west", "north", "south", "ready", "to", "build", "buy", "of", "no", "own", "individual", "corner", "facing", "low", "budget",
                               "best", "open", "farm", "phase", "tamil", "nadu", "village", "taluk", "unnamed", "na", "none"}


def searches(village: str, taluk: str) -> list[tuple[str, list[str]]]:
    where = " ".join(dict.fromkeys(x for x in (village, taluk) if x))
    return [(f"{where} new plotted development layout project plots for sale", []),
            (f"CMDA DTCP approved layout {where} plots project name", []),
            (f"residential plots projects in {where}", ["99acres.com"]),
            (f"plots project in {where}", ["housing.com"]),
            (f"plots for sale in {where}", ["magicbricks.com"])]


def _about_plots(text: str, limit: int = 9000) -> str:
    """The lines of a page that can name a development; a page of adverts is mostly menus."""
    if len(text) <= limit:
        return text
    lines = [re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", ln).strip(" *|#") for ln in text.splitlines()]
    keep = [ln[:260] for ln in dict.fromkeys(lines) if len(ln) > 12 and re.search(r"plot|layout|project|nagar|garden|avenue|enclave|city|phase|developer|promoter|approved|survey|acre", ln, re.I)]
    return "\n".join(keep)[:limit]


def pages(village: str, taluk: str, provider: str) -> list[websearch.Hit]:
    """Raises only when every search failed."""
    jobs = searches(village, taluk)
    ex = cf.ThreadPoolExecutor(max_workers=len(jobs))
    futs = [ex.submit(websearch.search, provider, q, d, 10) for q, d in jobs]
    done, _ = cf.wait(futs, timeout=websearch.waits(provider)[0])
    ex.shutdown(wait=False, cancel_futures=True)
    found, errors = [], []
    for f in futs:
        try:
            if f in done:
                found.append(f.result())
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    if not any(found):
        raise errors[0] if errors else websearch.SearchError("no answer in time")
    hits: dict[str, websearch.Hit] = {}
    for rank in range(10):  # take turns, so every search is represented
        for r in found:
            if rank < len(r) and "guideline" not in r[rank].title.lower():
                hits.setdefault(r[rank].url.split("?")[0].rstrip("/"), r[rank])
    out = list(hits.values())[:MAX_HITS]
    if websearch.can_read(provider):
        key = sound(village)
        named = lambda h: key and key in sound(h.title + h.url)  # noqa: E731
        targets = sorted((h for h in out if not any(h.host.endswith(b) for b in websearch.NO_READ)), key=lambda h: not named(h))[:READ_PAGES]
        ex = cf.ThreadPoolExecutor(max_workers=max(1, len(targets)))
        reads = {ex.submit(websearch.read, provider, h.url): h for h in targets}
        done, _ = cf.wait(list(reads), timeout=websearch.waits(provider)[1] + 10)
        ex.shutdown(wait=False, cancel_futures=True)
        for f in done:
            try:
                text = f.result()
            except Exception:  # noqa: BLE001 - what the search itself said about the page is still there
                continue
            if len(text) > 300:
                reads[f].snippet = _about_plots(text)
    return out


def real_name(name: str, village: str) -> str:
    """The name when it is one, '' for 'Residential Plots in Kovur' or 'Kovur Main Road'."""
    name = re.sub(r"\s*[,|(\u2013].*$", "", " ".join(str(name or "").split())).strip(" .-'\"")[:120]
    name = re.sub(r"\s+(?:in|at|near)\s+.*$", "", name, flags=re.I)
    place = {sound(w) for w in re.findall(r"[A-Za-z]{3,}", village)} - {""}
    own = [w for w in re.findall(r"[a-z]+", name.lower()) if w not in _COMMON and sound(w) not in place and not re.fullmatch(r"[ivx]+", w)]
    return name if any(len(w) >= 2 for w in own) and len(re.sub(r"\W", "", name)) >= 4 else ""


def _written(n: Any, text: str) -> bool:
    """The number stands in the text, with or without commas: 4950000 as '49,50,000', 49.5 as '49.50'."""
    try:
        v = float(n)
    except (TypeError, ValueError):
        return False
    return any(abs(float(t) - v) < 1e-6 for t in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", "", text)))


def _price(adverts: Any, hits: list[websearch.Hit], on: set[int]) -> dict[str, Any] | None:
    """{"text": '6500-7200', "url"} from the development's own adverts, None when there is none to trust. Only numbers written on a page that names it count."""
    from . import area_prices

    raw = []
    for a in adverts if isinstance(adverts, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get("page"), int) or a["page"] - 1 not in on:
            continue
        h = hits[a["page"] - 1]
        if all(_written(a[k], f"{h.title} {h.snippet}") for k in ("size", "price", "per_sqft") if a.get(k)):
            raw.append({**a, "url": h.url, "site": h.host})
    return area_prices.layout_prices(raw, "asking")


def find(village: str, taluk: str, district: str, provider: str, model: str, ask: Callable[[str, str], Any] | None = None,
         hits: list[websearch.Hit] | None = None) -> list[dict[str, Any]]:
    """[{name, village, developer, plots, survey_numbers, rera_no, no, year, urls, seen, price}] as the websites write them, every name checked."""
    from . import gemini

    hits = pages(village, taluk, provider) if hits is None else hits
    if not hits:
        return []
    evidence = "\n\n".join(f"[{i}] {h.title}\nSITE: {h.host}\n{h.snippet[:9000]}" for i, h in enumerate(hits, 1))[:90000]
    prompt = PROMPT.format(village=village, place=", ".join(x for x in (village, taluk, district) if x)) + evidence
    if ask is None:
        raw = gemini.extract_json(gemini._generate(prompt, model, search=False, json_mode=True, temperature=0.0)[0])
    else:
        raw = ask(prompt, model)
    squashed = [websearch._squash(f"{h.title} {h.snippet} {h.url}") for h in hits]
    out: dict[str, dict[str, Any]] = {}
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, dict) or not (name := real_name(x.get("name"), f"{village} {x.get('village') or ''}")):
            continue
        sq = websearch._squash(name)
        on = [i for i, t in enumerate(squashed) if sq in t]
        if not on:
            continue  # not written on any page
        text = " ".join(f"{hits[i].title} {hits[i].snippet}" for i in on)
        plots = x.get("plots") if isinstance(x.get("plots"), int) and 2 <= x["plots"] <= 5000 and re.search(rf"(?<!\d){x['plots']}(?!\d)", text) else None
        surveys = [s for s in x.get("survey_numbers") or [] if isinstance(s, str) and re.search(r"\d", s) and websearch._squash(s) in websearch._squash(text)]
        year = x.get("year") if isinstance(x.get("year"), int) and 1990 <= x["year"] <= 2100 and str(x["year"]) in text else None
        has = lambda k: str(x[k]).strip() if x.get(k) and websearch._squash(str(x[k])) in websearch._squash(text) else ""  # noqa: E731
        item = {"name": name, "village": str(x.get("village") or village).strip()[:80], "developer": has("developer")[:120], "plots": plots, "survey_numbers": surveys[:40],
                "rera_no": has("rera_no")[:80], "no": has("approval_no")[:60], "year": year, "urls": [hits[i].url for i in on][:6], "seen": len({hits[i].host for i in on})}
        item["price"] = _price(x.get("adverts"), hits, set(on))
        if sq not in out:
            out[sq] = item
    return list(out.values())
