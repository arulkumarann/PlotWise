"""Web research on a layout. Two searches can do the whole job, and Settings says which is the main one and which the backup: Jina
(s.jina.ai search + r.jina.ai reader, paid by tokens) and our own (SearXNG + Crawl4AI on the server, free, see own_search.py).
Tavily, Serper and Brave can search but not open pages.

Flow (all parallel, hard time limits, failures never block the run):
  1. a few searches (SERP only, ~1 s each): portals/RERA, launch date, and verified.realestate for RERA layouts
  2. rank + drop pages that are not about this layout
  3. read the best few pages in parallel (Jina Reader), keep only the relevant parts
The result is *evidence* for Gemini; facts are never taken from it directly.
"""
from __future__ import annotations

import concurrent.futures as cf
import re
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import env
from . import jina_keys, lead_log, own_search, plain

TIMEOUT = httpx.Timeout(25.0, connect=8.0)
READ_TIMEOUT = httpx.Timeout(24.0, connect=8.0)
SERP_WAIT_S = 10   # searches normally finish in 1-2 s
READ_WAIT_S = 13   # pages that are slower than this are dropped; the run never waits on them
VERIFIED_EXTRA_S = 14  # ...except the RERA mirror, the richest page, which is slow on a cold fetch and then cached
CACHE_TTL_S = 6 * 3600

GENERIC = {"nagar", "city", "layout", "garden", "gardens", "avenue", "enclave", "phase", "plots", "plot", "estate", "township",
           "town", "park", "homes", "villas", "meadows", "residency", "colony", "extension", "ext", "the", "sri", "new",
           "omr", "ecr", "gst", "chennai", "sector", "block", "and"}
NO_READ = ("facebook.com", "instagram.com", "youtube.com", "twitter.com", "x.com", "linkedin.com", "99acres.com", "pinterest.com")
VERIFIED_SITE = "verified.realestate"


class SearchError(RuntimeError):
    pass


class SiteRefused(SearchError):
    """The website itself refused: it is left alone, no other reader is sent to it."""


@dataclass
class Hit:
    title: str
    url: str
    snippet: str
    published: str = ""
    provider: str = ""

    @property
    def host(self) -> str:
        return urlparse(self.url).netloc.lower().removeprefix("www.")


def configured_providers() -> list[str]:
    e = env()
    return [n for n, k in (("jina", e.jina_keys), ("own", own_search.installed()), ("tavily", e.tavily_api_key), ("serper", e.serper_api_key), ("brave", e.brave_api_key)) if k]


def pick_provider(preference: str = "auto") -> str:
    have = configured_providers()
    if preference != "auto":
        return preference if preference in have else ""
    return have[0] if have else ""


def chain(s: dict[str, Any]) -> str:
    """The main search and its backup, as Settings says: 'jina+own'. The backup is asked only for what the main one could not answer."""
    main, want = pick_provider(str(s["web.provider"])), str(s["web.backup"])
    rest = [n for n in configured_providers() if n != main]
    backup = want if want in rest else rest[0] if want == "auto" and rest else ""
    return "+".join(n for n in (main, backup) if n)


def one_site(provider: str) -> bool:
    """These searches can be limited to one website."""
    return provider.split("+")[0] in ("jina", "own")


def can_read(provider: str) -> bool:
    """One of them can open a page and give its text."""
    return any(n in _READERS for n in provider.split("+"))


def waits(provider: str) -> tuple[float, float]:
    """How long all searches, and all pages, of one step may take (s). Our own search asks its engines slowly, one question at a time."""
    return (90, 75) if "own" in provider.split("+") else (SERP_WAIT_S, READ_WAIT_S)


def split_domains(text: str) -> list[str]:
    return [d.strip().lower().removeprefix("https://").removeprefix("http://").strip("/") for d in (text or "").replace("\n", ",").split(",") if d.strip()]


def _client(transport: httpx.BaseTransport | None, timeout: httpx.Timeout = TIMEOUT) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=transport)


ACCOUNT: dict[str, str] = {"error": ""}  # why our search account does not work (no credit, wrong key), until a search works again


def _raise(r: httpx.Response, name: str) -> None:
    if r.status_code >= 400:
        e = SearchError(f"{name} failed: HTTP {r.status_code} {r.text[:100]}")
        if r.status_code in (401, 402, 403):
            ACCOUNT["error"] = plain.web(e)
        raise e
    ACCOUNT["error"] = ""


def account_error(provider: str = "") -> str:
    """Why no website can be read at all, in plain words: no credit or a wrong key. Empty = nothing known to be wrong, or a backup works."""
    main, _, backup = (provider or pick_provider()).partition("+")
    if backup == "own":
        return ""
    if main == "jina":
        bad = jina_keys.no_key_works()
        return plain.web(f"Jina: {bad}") if bad else ""
    return ACCOUNT["error"]


def _jina(what: str, url: str, headers: dict[str, str], key_codes: tuple[int, ...], transport: httpx.BaseTransport | None,
          timeout: httpx.Timeout = TIMEOUT, params: dict[str, str] | None = None) -> httpx.Response:
    """One request to Jina with the first key that has credit."""
    with _client(transport, timeout) as c:
        r = jina_keys.ask(lambda key: c.get(url, params=params, headers={**headers, "Authorization": f"Bearer {key}"}), key_codes, transport)
    if r is None:
        raise SearchError(f"{what} failed: {jina_keys.no_key_works() or 'no key'}")
    return r


# ------------------------------------------------------------------ providers
def search_jina(query: str, domains: list[str], n: int, transport: httpx.BaseTransport | None = None) -> list[Hit]:
    """SERP only (no page content): cheap and about 1 s. `domains[0]` limits the search to that site."""
    headers = {"Accept": "application/json", "X-Respond-With": "no-content"}
    if domains:
        headers["X-Site"] = domains[0]
    r = _jina("Jina search", "https://s.jina.ai/", headers, (401, 403), transport, params={"q": query})  # no page is opened here: a 403 is about the key too
    if r.status_code == 422 and "No search results" in r.text:
        return []  # Jina's way of saying "nothing found for this query": an empty result, not a failure
    _raise(r, "Jina search")
    return [Hit(x.get("title") or "", x.get("url") or "", (x.get("description") or x.get("content") or "")[:700], x.get("date") or "", "jina")
            for x in (r.json().get("data") or [])[:n] if x.get("url")]


def read_jina(url: str, transport: httpx.BaseTransport | None = None) -> str:
    """Page text as markdown via Jina Reader. Fast 'html' page-ready timing; JS-only pages may come back empty."""
    headers = {"Accept": "application/json", "X-Retain-Images": "none", "X-Respond-Timing": "html", "X-Timeout": "18"}
    r = _jina("Jina Reader", "https://r.jina.ai/" + url, headers, (401,), transport, READ_TIMEOUT)
    if r.status_code == 429:  # our account, not the page
        _raise(r, "Jina Reader")
    if r.status_code >= 400:
        return ""
    return ((r.json().get("data") or {}).get("content") or "").strip()


def search_own(query: str, domains: list[str], n: int, transport: httpx.BaseTransport | None = None) -> list[Hit]:
    """SearXNG on this server. `domains[0]` limits the search to that site."""
    try:
        rows = own_search.search(query, domains[0] if domains else "", n, transport)
    except own_search.OwnSearchError as e:
        raise SearchError(f"Own search: {e}") from e
    return [Hit(x.get("title") or "", x.get("url") or "", (x.get("description") or "")[:700], "", "own") for x in rows[:n] if x.get("url")]


def read_own(url: str, transport: httpx.BaseTransport | None = None) -> str:
    """Page text as markdown via Crawl4AI on this server. SiteRefused when the site does not want to be read."""
    try:
        d = own_search.read(url, transport)
    except own_search.OwnSearchError as e:
        raise SearchError(f"Own search: {e}") from e
    if d.get("blocked"):
        raise SiteRefused(f"Own search: {urlparse(url).netloc} does not let us read its pages")
    return (d.get("content") or "").strip()


def search_tavily(query: str, domains: list[str], n: int, transport: httpx.BaseTransport | None = None) -> list[Hit]:
    body: dict[str, Any] = {"query": query, "search_depth": "advanced", "max_results": n, "include_answer": False}
    if domains:
        body["include_domains"] = domains
    with _client(transport) as c:
        r = c.post("https://api.tavily.com/search", json=body, headers={"Authorization": f"Bearer {env().tavily_api_key}"})
    _raise(r, "Tavily")
    return [Hit(x.get("title", ""), x.get("url", ""), x.get("content", ""), x.get("published_date", "") or "", "tavily")
            for x in r.json().get("results", [])]


def search_serper(query: str, domains: list[str], n: int, transport: httpx.BaseTransport | None = None) -> list[Hit]:
    q = query + (" (" + " OR ".join(f"site:{d}" for d in domains) + ")" if domains else "")
    with _client(transport) as c:
        r = c.post("https://google.serper.dev/search", json={"q": q, "gl": "in", "num": n}, headers={"X-API-KEY": env().serper_api_key})
    _raise(r, "Serper")
    return [Hit(x.get("title", ""), x.get("link", ""), x.get("snippet", ""), x.get("date", "") or "", "serper") for x in r.json().get("organic", [])]


def search_brave(query: str, domains: list[str], n: int, transport: httpx.BaseTransport | None = None) -> list[Hit]:
    q = query + (" (" + " OR ".join(f"site:{d}" for d in domains) + ")" if domains else "")
    with _client(transport) as c:
        r = c.get("https://api.search.brave.com/res/v1/web/search", params={"q": q, "count": n, "country": "IN"},
                  headers={"X-Subscription-Token": env().brave_api_key, "Accept": "application/json"})
    _raise(r, "Brave")
    return [Hit(x.get("title", ""), x.get("url", ""), x.get("description", ""), x.get("age", "") or "", "brave")
            for x in r.json().get("web", {}).get("results", [])]


_READERS = {"jina": lambda url, t: read_jina(url, t) if t else read_jina(url), "own": lambda url, t: read_own(url, t)}
_PROVIDERS = {"jina": search_jina, "own": search_own, "tavily": search_tavily, "serper": search_serper, "brave": search_brave}


def search(provider: str, query: str, domains: list[str], n: int, transport: httpx.BaseTransport | None = None) -> list[Hit]:
    """`provider` is one name or main+backup. The backup is asked when the main one failed, not when it simply found nothing."""
    names = [p for p in provider.split("+") if p in _PROVIDERS]
    if not names:
        raise SearchError("no web-search provider is configured")
    first: Exception | None = None
    for p in names:
        try:
            out = _PROVIDERS[p](query, domains, n, transport)
            if first is not None:
                _say_backup(names[0], p, first)
            return out
        except (SearchError, httpx.HTTPError) as e:
            first = first or e
    raise first  # type: ignore[misc]


def read(provider: str, url: str, transport: httpx.BaseTransport | None = None) -> str:
    """The text of a page with the main reader, or the backup when that one failed or got nothing. Empty = nobody could read it."""
    first: Exception | None = None
    for p in (p for p in provider.split("+") if p in _READERS):
        try:
            if text := _READERS[p](url, transport):
                return text
        except SiteRefused:
            return ""
        except (SearchError, httpx.HTTPError) as e:
            first = first or e
    if first is not None:
        raise first
    return ""


_said: dict[str, float] = {}


def _say_backup(main: str, backup: str, why: Exception) -> None:
    """One line an hour in the Activity log while the backup search does the work."""
    if time.time() - _said.get(main, 0) > 3600:
        _said[main] = time.time()
        lead_log.log("system", f"Website search: {NAMES.get(main, main)} did not work ({plain.web(why)}), so {NAMES.get(backup, backup)} is used", "warn")


NAMES = {"jina": "Jina", "own": "our own search (SearXNG)", "tavily": "Tavily", "serper": "Serper", "brave": "Brave"}


# ------------------------------------------------------------------ relevance + trimming
def distinctive_tokens(project: str) -> list[str]:
    toks = [t for t in re.findall(r"[a-z0-9]+", project.lower()) if len(t) > 1]
    key = [t for t in toks if t not in GENERIC and not re.fullmatch(r"i{1,3}|iv|v|\d", t)]
    return (key or toks)[:2]


# What TNRERA adds to a name and no property site uses: "NEW EXTENSION, PHASE IX", "Sector - J", "- II", "Phase-2"
_REG_TAIL = re.compile(r"[\s,(\-\u2013]*\b(?:new\s+)?(?:extension|extn|phase|sector|block)\b.*$|[\s,(\-\u2013]+(?:[ivx]{1,5}|\d{1,2})\)?\s*$", re.I)


def plain_name(project: str) -> str:
    """The name buyers and websites use: 'METRO OMR CASTLE CITY NEW EXTENSION, PHASE IX' -> 'METRO OMR CASTLE CITY'."""
    full = " ".join((project or "").split())
    cut = _REG_TAIL.sub("", full, count=1).strip(" ,-\u2013(")
    return cut if len(re.sub(r"\W", "", cut)) >= 4 else full


def clean_place(village: str) -> str:
    """'Thaiyur "B"' / 'Thaiyur- B' -> 'Thaiyur': the revenue-village letter is not part of the place's name."""
    return re.sub(r"[\s\-\u2013]*[\"'\u201c(]?\b[A-D]\b[\"'\u201d)]?\s*$", "", " ".join((village or "").split())).strip() or (village or "").strip()


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower().replace("&", "and"))


def is_relevant(hit: Hit, project: str, place: str = "") -> bool:
    """The page names this development: its plain name in one piece, or all its distinctive words. One lone word ('capital', 'square')
    is too common, so it also needs the place."""
    raw = f"{hit.title} {hit.snippet} {hit.url}"
    if _squash(plain_name(project)) in _squash(raw):
        return True
    text, toks = raw.lower(), distinctive_tokens(plain_name(project))
    if not toks or not all(t in text for t in toks):
        return False
    return len(toks) > 1 or bool(place) and clean_place(place).lower() in text


_MONEY = re.compile(r"\u20b9|\brs\.?\s?\d|\blac\b|lakh|/\s?sq", re.I)


def focus(content: str, project: str, limit: int = 6500) -> str:
    """Keep the head of the page plus the lines around mentions of the layout, within `limit` characters."""
    if len(content) <= limit:
        return content
    lines = content.splitlines()
    toks = distinctive_tokens(project)
    keep: set[int] = set(range(min(20, len(lines))))
    for i, ln in enumerate(lines):
        low = ln.lower()
        if any(t in low for t in toks) or re.search(r"survey|total plots|no of plots|launch|rera|sq\.? ?ft|per sq|plottable|extent|layout area", low):
            keep.update(range(max(0, i - 2), min(len(lines), i + 4)))
    out, size = [], 0
    for i in sorted(keep):
        ln = lines[i].strip()
        if ln and size + len(ln) < limit:
            out.append(ln)
            size += len(ln) + 1
    return "\n".join(out)


def _rank(hits: list[Hit], domains: list[str]) -> list[Hit]:
    """The RERA mirror first (areas, plots), then pages that show a price, preferred sites before others."""
    def key(h: Hit) -> tuple[int, int]:
        return (0 if h.host == VERIFIED_SITE else 1 if _MONEY.search(h.snippet) else 2, 0 if any(h.host.endswith(d) for d in domains) else 1)
    return sorted(hits, key=key)


# ------------------------------------------------------------------ the researcher
_cache: dict[tuple, tuple[float, list[Hit]]] = {}
_cache_lock = threading.Lock()


def research(
    project: str, village: str, district: str, developer: str, *, provider: str, domains: list[str], n: int,
    read_pages: int = 3, rera_no: str = "", transport: httpx.BaseTransport | None = None, taluk: str = "", fresh: bool = False,
) -> list[Hit]:
    """Cached for a few hours: re-preparing an analysis is instant and costs no search tokens."""
    key = (provider, project.lower(), village.lower(), district.lower(), rera_no, n, read_pages)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL_S and transport is None and not fresh:
            return list(hit[1])
    result = _research(project, village, district, developer, provider=provider, domains=domains, n=n,
                       read_pages=read_pages, rera_no=rera_no, transport=transport, taluk=taluk)
    if transport is None and result:
        with _cache_lock:
            _cache[key] = (time.time(), list(result))
    return result


def _research(
    project: str, village: str, district: str, developer: str, *, provider: str, domains: list[str], n: int,
    read_pages: int, rera_no: str, transport: httpx.BaseTransport | None, taluk: str = "",
) -> list[Hit]:
    """Find pages about this layout (portals, RERA mirror, launch news) and read the best ones. Never raises on partial failure."""
    name, village = plain_name(project), clean_place(village)
    place = " ".join(x for x in (village, district) if x)
    near = " ".join(x for x in (village, taluk or district) if x)
    maker = " ".join(re.sub(r"\b(?:private|pvt|limited|ltd|llp)\b.*", "", developer or "", flags=re.I).split()[:3])
    jobs: list[tuple[str, list[str]]] = [
        (f"{name} {near} {maker} plots launched total plots sizes".replace("  ", " "), []),  # the name as websites write it
        (f'"{project}" {place} plots RERA total plots survey no', []),
    ]
    if one_site(provider) and rera_no:
        jobs.append((f"{project} {rera_no}", [VERIFIED_SITE]))
    if not one_site(provider) and domains:
        jobs[2] = (jobs[2][0], domains)

    found: list[Hit] = []
    errors: list[str] = []
    ex = cf.ThreadPoolExecutor(max_workers=len(jobs))
    futs = [ex.submit(search, provider, q, d, max(n, 10), transport) for q, d in jobs]  # take them all, choose afterwards
    done, _pending = cf.wait(futs, timeout=waits(provider)[0])
    ex.shutdown(wait=False, cancel_futures=True)  # NOT "with": leaving a with-block would wait for the slow ones
    for f in futs:
        if f in done:
            try:
                found += f.result()
            except Exception as e:  # noqa: BLE001
                errors.append(str(e)[:100])
    if not found and errors:
        raise SearchError(errors[0])

    seen: set[str] = set()
    hits: list[Hit] = []
    for h in found:
        if h.url and h.url not in seen and (h.snippet or h.title) and is_relevant(h, project, village):
            seen.add(h.url)
            hits.append(h)
    ranked = _rank(hits, domains)
    mirror = [h for h in ranked if h.host == VERIFIED_SITE][:2]  # it lists every layout of a village: more would crowd out all other sites
    hits = (mirror + [h for h in ranked if h.host != VERIFIED_SITE])[: max(n, 1)]

    if can_read(provider) and read_pages > 0:
        targets = [h for h in hits if not any(h.host.endswith(b) for b in NO_READ)][:read_pages]
        ex = cf.ThreadPoolExecutor(max_workers=max(1, len(targets)))
        fut = {ex.submit(read, provider, h.url, transport): h for h in targets}
        done, pending = cf.wait(list(fut), timeout=waits(provider)[1])
        slow_key_page = [f for f in pending if fut[f].host == VERIFIED_SITE]
        if slow_key_page:
            more, _ = cf.wait(slow_key_page, timeout=VERIFIED_EXTRA_S)
            done = set(done) | set(more)
        ex.shutdown(wait=False, cancel_futures=True)
        for f in done:
            try:
                text = f.result()
            except Exception:  # noqa: BLE001
                continue
            if len(text) > 200:
                h = fut[f]
                # the RERA mirror is a compact, structured page: keep all of it (areas sit near the bottom)
                body = text[:9000] if h.host == VERIFIED_SITE else focus(text, project)
                h.snippet = (h.snippet + "\n\n" + body)[:10000]
    return hits
