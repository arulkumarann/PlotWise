"""PlotWise's own web search: SearXNG finds the pages, Crawl4AI opens them. No key and no cost per search. Listens on this computer only.
PlotWise starts it when it is needed and stops it when it has been idle (backend/app/services/own_search.py); install it once with install.py.

  GET /search?q=...&site=...&n=8   {"data": [{title, url, description}]}
  GET /read?url=...                {"data": {title, url, content, status, blocked}}
  GET /stats                       what was asked, what came from the store, and which search engine or site refused

Rules: a site's robots.txt is respected. When a site or a search engine refuses or asks for a CAPTCHA it is left alone for a while and the
next one is used; nothing here tries to get past a block.
"""
from __future__ import annotations

import asyncio
import collections
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

import httpx
from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
from crawl4ai.utils import RobotsParser
from fastapi import FastAPI, HTTPException
from pypdf import PdfReader

HOME = Path(os.environ.get("PLOTWISE_SEARCH_HOME") or Path(__file__).resolve().parents[1] / "data" / "search")
SEARX_PORT = int(os.environ.get("PLOTWISE_SEARX_PORT", "18899"))
SEARX = f"http://127.0.0.1:{SEARX_PORT}"
# Tried in turn. "google cse" is left out on purpose: Google planned to end whole-web search on that route on 1 Jan 2027.
ENGINES = [e.strip() for e in os.environ.get("SEARCH_ENGINES", "duckduckgo,yahoo").split(",") if e.strip()]
GAP_S = float(os.environ.get("ENGINE_GAP_S", "2.0"))  # least time between two searches on one engine
REST_S = 900  # an engine that refused is not asked again for this long
SEARCH_TTL, READ_TTL = 7 * 86400, 86400
PAGES_AT_ONCE = 4
SITE_REST_S = 6 * 3600  # a site that blocked us is left alone for this long
MAX_PDF = 15_000_000
BLOCKED = re.compile(r"request blocked|access denied|protected by\s*\W*\[?!?\[?akamai|captcha|verify you are human|unusual traffic|are you a robot", re.I)

stats: collections.Counter = collections.Counter()
last_used: dict[str, float] = {}
resting: dict[str, tuple[float, str]] = {}
locks: dict[str, asyncio.Lock] = collections.defaultdict(asyncio.Lock)
page_slots = asyncio.Semaphore(PAGES_AT_ONCE)
crawler: AsyncWebCrawler | None = None
robots = RobotsParser()
sites_resting: dict[str, float] = {}
turn = 0

db = sqlite3.connect(HOME / "cache.db", check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, at REAL, body TEXT)")


def cached(key: str, ttl: float):
    row = db.execute("SELECT at, body FROM cache WHERE key=?", (key,)).fetchone()
    return json.loads(row[1]) if row and time.time() - row[0] < ttl else None


def remember(key: str, body) -> None:
    db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, time.time(), json.dumps(body, ensure_ascii=False)))
    db.commit()


SETTINGS = """use_default_settings:
  engines: {{keep_only: [{names}]}}
general: {{instance_name: plotwise-search}}
search: {{safe_search: 0, formats: [html, json]}}
server: {{port: {port}, bind_address: "127.0.0.1", secret_key: "{secret}", limiter: false}}
outgoing: {{request_timeout: 6.0}}
engines:
{engines}
"""


def start_searxng() -> subprocess.Popen:
    """SearXNG runs as a part of this service: it starts and stops with it."""
    at = HOME / "searxng.yml"
    at.write_text(SETTINGS.format(port=SEARX_PORT, secret=secrets.token_hex(32), names=", ".join(ENGINES),
                                  engines="\n".join(f"  - {{name: {e}, disabled: false, inactive: false}}" for e in ENGINES)), encoding="utf-8")
    py = HOME / "venv-searxng" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    log = open(HOME / "searxng.log", "w", encoding="utf-8")  # noqa: SIM115 - open as long as SearXNG runs
    return subprocess.Popen([str(py), "-m", "searx.webapp"], cwd=HOME / "searxng", stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                            env={**os.environ, "SEARXNG_SETTINGS_PATH": str(at), "PYTHONUTF8": "1"})


async def wait_for_searxng(child: subprocess.Popen) -> None:
    for _ in range(120):
        if child.poll() is not None:
            raise RuntimeError("SearXNG did not start, see searxng.log")
        try:
            async with httpx.AsyncClient(timeout=2) as c:
                if (await c.get(SEARX + "/healthz")).status_code == 200:
                    return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.5)
    raise RuntimeError("SearXNG did not answer in a minute, see searxng.log")


@asynccontextmanager
async def lifespan(_: FastAPI):
    global crawler
    db.execute("DELETE FROM cache WHERE at < ?", (time.time() - SEARCH_TTL,))
    db.commit()
    child = start_searxng()
    try:
        crawler = AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False))
        await asyncio.gather(wait_for_searxng(child), crawler.start())
        yield
        await crawler.close()
    finally:
        child.terminate()


app = FastAPI(lifespan=lifespan)


def site_of(host: str) -> str:
    """'beta.housing.com' -> 'housing.com': when a site refused, its other addresses are left alone too."""
    parts = host.split(":")[0].split(".")
    return ".".join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gov", "ac", "nic") else parts[-2:])


async def ask_engine(engine: str, q: str) -> list[dict] | None:
    """Results of one engine; None when it refused or failed (it then rests)."""
    async with locks["engine:" + engine]:
        wait = last_used.get(engine, 0) + GAP_S - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        last_used[engine] = time.time()
        if resting.get(engine, (0, ""))[0] > time.time():
            return None
        try:
            async with httpx.AsyncClient(timeout=12) as c:
                r = await c.get(f"{SEARX}/search", params={"q": q, "format": "json", "language": "en", "engines": engine})
            r.raise_for_status()
            j = r.json()
        except (httpx.HTTPError, ValueError) as e:
            stats[f"{engine}: failed"] += 1
            resting[engine] = (time.time() + 60, type(e).__name__)
            return None
    if j.get("unresponsive_engines"):
        why = str(j["unresponsive_engines"][0][1])
        stats[f"{engine}: refused ({why})"] += 1
        resting[engine] = (time.time() + (REST_S if re.search("captcha|denied|many|suspend", why, re.I) else 60), why)
        return None
    stats[f"{engine}: answered"] += 1
    return j.get("results") or []


@app.get("/search")
async def search(q: str, site: str = "", n: int = 8):
    global turn
    query = f"{q} site:{site}" if site else q
    key = "s:" + query.lower()
    if (hit := cached(key, SEARCH_TTL)) is not None:
        stats["search: from cache"] += 1
        return {**hit, "data": hit["data"][:n], "cached": True}
    turn += 1
    order = ENGINES[turn % len(ENGINES):] + ENGINES[:turn % len(ENGINES)]
    empty = False
    for e in order:
        rows = await ask_engine(e, query)
        if rows is None:
            continue
        data = [{"title": x.get("title") or "", "url": x["url"], "description": (x.get("content") or "")[:700]} for x in rows
                if (x.get("url") or "").startswith("http") and (not site or urlparse(x["url"]).netloc.lower().endswith(site))]
        if data:
            body = {"data": data[:20], "engine": e}
            remember(key, body)
            return {**body, "data": data[:n], "cached": False}
        empty = True
    if empty:
        return {"data": [], "engine": "", "cached": False}
    raise HTTPException(503, "every search engine is refusing right now: " + "; ".join(f"{e} ({w})" for e, (_, w) in resting.items()))


def public(url: str) -> bool:
    """Only real web addresses: a search result must not make this computer open its own or its network's pages."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        return all(ipaddress.ip_address(i[4][0]).is_global for i in socket.getaddrinfo(u.hostname, None))
    except (OSError, ValueError):
        return False


def pdf_text(body: bytes) -> str:
    return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(body)).pages[:30]).strip()


async def open_pdf(url: str) -> str | None:
    """The text of a PDF; None when the address is not a PDF. Redirects are not followed, so the address checked is the one opened."""
    try:
        async with httpx.AsyncClient(timeout=15) as c, c.stream("GET", url) as r:
            if r.status_code != 200 or "pdf" not in r.headers.get("content-type", "").lower():
                return None
            if not await robots.can_fetch(url, "*"):
                return ""
            body = b""
            async for part in r.aiter_bytes():
                body += part
                if len(body) > MAX_PDF:
                    return ""
        return await asyncio.to_thread(pdf_text, body)
    except Exception:  # noqa: BLE001
        return None


async def open_page(url: str) -> dict:
    """{url, title, content, status}. An empty content means the page could not be used; "status" says why."""
    if (hit := cached("r:" + url, READ_TTL)) is not None:
        stats["read: from cache"] += 1
        return hit
    if not await asyncio.to_thread(public, url):
        return {"url": url, "title": "", "content": "", "status": "not a public address"}
    host = (urlparse(url).hostname or "").removeprefix("www.")
    if sites_resting.get(site_of(host), 0) > time.time():
        stats["read: site is resting"] += 1
        return {"url": url, "title": "", "content": "", "status": "this site blocked us earlier, left alone for now", "blocked": True}
    async with page_slots:
        if url.lower().split("?")[0].endswith(".pdf") and (pdf := await open_pdf(url)):
            out = {"url": url, "title": url.rsplit("/", 1)[-1], "content": pdf, "status": "pdf"}
            stats["read: pdf ok"] += 1
            remember("r:" + url, out)
            return out
        try:
            r = await crawler.arun(url, config=CrawlerRunConfig(cache_mode=CacheMode.BYPASS, verbose=False, check_robots_txt=True, page_timeout=18000))
        except Exception as e:  # noqa: BLE001
            if pdf := await open_pdf(url):
                out = {"url": url, "title": "", "content": pdf, "status": "pdf"}
                stats["read: pdf ok"] += 1
                remember("r:" + url, out)
                return out
            stats["read: failed"] += 1
            return {"url": url, "title": "", "content": "", "status": type(e).__name__}
    text = (r.markdown.raw_markdown if r.markdown else "") or ""
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)).strip()
    code = r.status_code or 0
    final = getattr(r, "redirected_url", None) or url
    if not await asyncio.to_thread(public, final):
        text, code = "", 0
    if not r.success and code == 0 and (pdf := await open_pdf(url)):  # a PDF whose address does not say so
        out = {"url": url, "title": "", "content": pdf, "status": "pdf"}
        stats["read: pdf ok"] += 1
        remember("r:" + url, out)
        return out
    if code in (403, 406, 429) or (len(text) < 3000 and BLOCKED.search(text)):
        sites_resting[site_of(host)] = time.time() + SITE_REST_S
        stats[f"read: {host} blocked us"] += 1
        return {"url": url, "title": "", "content": "", "status": "the site blocked us", "blocked": True}
    ok = r.success and code < 400 and len(text) > 200
    stats["read: ok" if ok else f"read: no page ({code})"] += 1
    out = {"url": url, "title": (r.metadata or {}).get("title") or "", "content": text if ok else "", "status": str(code) if ok else f"{code} {(r.error_message or '')[:80]}".strip()}
    if ok:
        remember("r:" + url, out)
    return out


@app.get("/read")
async def read(url: str):
    return {"data": await open_page(url)}


@app.get("/stats")
def show_stats():
    return {"counts": dict(stats), "resting": {e: {"seconds": round(t - time.time()), "why": w} for e, (t, w) in resting.items() if t > time.time()}, "engines": ENGINES,
            "sites_resting": [h for h, t in sites_resting.items() if t > time.time()]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 18898, log_level="warning")
