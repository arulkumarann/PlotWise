"""Google Maps pin links and typed coordinates -> latitude / longitude.

A lead's "Pin location" is usually a short link (https://maps.app.goo.gl/xxxx). Opening it redirects to a long Google Maps
address that carries the coordinates. Only Google's own hosts are ever contacted (every redirect hop is checked), so a pasted
link cannot make the server fetch some other address.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlparse

import httpx

NOT_A_PIN = "Not a map pin"
_NOT_PIN_HOSTS = ("share.google", "g.page")  # a Google search/business page or a website: no coordinates to read
DOH_HOSTS = {"goo.gl"}  # Indian ISPs (Airtel's spam filter) answer for this one domain with a dead address: ask Google's DNS directly
TN_BOUNDS = (8.0, 13.7, 76.1, 80.5)  # lat min, lat max, lon min, lon max: Tamil Nadu with a small margin
INDIA_BOUNDS = (6.0, 37.5, 68.0, 98.0)
_MAX_HOPS = 6

_LINK = re.compile(
    r"https?://(?:maps\.app\.goo\.gl|goo\.gl/maps|(?:www\.)?google\.[a-z.]{2,6}/maps|maps\.google\.[a-z.]{2,6}|share\.google/|g\.page/)[^\s<>\"')\]]*", re.I)

_PATTERNS = [  # most exact first: the dropped pin, then the map centre, then query-style parameters
    re.compile(r"!3d(-?\d{1,3}\.\d+)!4d(-?\d{1,3}\.\d+)"),
    re.compile(r"@(-?\d{1,3}\.\d+),(-?\d{1,3}\.\d+)"),
    re.compile(r"[?&](?:q|ll|query|destination|daddr|center|sll)=(?:loc:)?(-?\d{1,3}\.\d+)(?:,|%2C|%2c|\+|%20)\s*(-?\d{1,3}\.\d+)"),
]
_DIRECTIONS = re.compile(r"/maps/dir/([^?]*)")
_PLAIN = re.compile(r"(?<![\d.])(-?\d{1,2}\.\d{3,})\s*[,;/ ]\s*(-?\d{2,3}\.\d{3,})(?![\d.])")


@dataclass
class Pin:
    lat: float
    lon: float
    source: str  # link | text
    in_tn: bool


def _ok(lat: float, lon: float, bounds: tuple[float, float, float, float]) -> bool:
    return bounds[0] <= lat <= bounds[1] and bounds[2] <= lon <= bounds[3]


def _make(lat: float, lon: float, source: str) -> Pin | None:
    if not _ok(lat, lon, INDIA_BOUNDS):
        return None
    return Pin(round(lat, 6), round(lon, 6), source, _ok(lat, lon, TN_BOUNDS))


def coords_in(text: str, source: str = "link") -> Pin | None:
    """Coordinates written inside a (long) Google Maps address."""
    t = unquote(text or "")
    way = _DIRECTIONS.search(t)
    if way:  # directions run from where the sender stood to the land: only the last stop counts
        stops = [x for x in re.split(r"/(?:@|data=|am=)", way.group(1))[0].split("/") if x.strip()]
        m = re.fullmatch(r"\s*(-?\d{1,3}\.\d+),[+\s]*(-?\d{1,3}\.\d+)\s*", stops[-1]) if stops else None
        return _make(float(m.group(1)), float(m.group(2)), source) if m else None
    for pat in _PATTERNS:
        for m in pat.finditer(t):
            p = _make(float(m.group(1)), float(m.group(2)), source)
            if p:
                return p
    return None


def coords_typed(text: str) -> Pin | None:
    """'13.0416, 80.0393' written out in a message."""
    for m in _PLAIN.finditer(text or ""):
        a, b = float(m.group(1)), float(m.group(2))
        p = _make(a, b, "text") or _make(b, a, "text")  # somebody typed lon, lat
        if p and p.in_tn:
            return p
    return None


def find_links(text: str) -> list[str]:
    out: list[str] = []
    for m in _LINK.finditer(text or ""):
        u = m.group(0).rstrip(".,;:!?")
        if u not in out:
            out.append(u)
    return out


def _host_ok(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    h = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not h or re.fullmatch(r"[\d.:]+", h):
        return False
    return h in ("maps.app.goo.gl", "goo.gl") or bool(re.fullmatch(r"(?:[a-z0-9-]+\.)*google\.[a-z]{2,3}(?:\.[a-z]{2})?", h))


_doh_cache: dict[str, tuple[float, str]] = {}


def doh_lookup(host: str) -> str | None:
    """The real IPv4 address of `host` from Google's DNS over HTTPS (reached by its own address, so the local DNS is not involved)."""
    hit = _doh_cache.get(host)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    try:
        r = httpx.get("https://8.8.8.8/resolve", params={"name": host, "type": "A"}, headers={"accept": "application/dns-json"}, timeout=8.0)
        for a in r.json().get("Answer", []):
            ip = str(a.get("data", ""))
            if a.get("type") == 1 and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", ip):
                _doh_cache[host] = (time.time(), ip)
                return ip
    except Exception:  # noqa: BLE001 - then the normal way is tried
        return None
    return None


def _get_via_doh(c: httpx.Client, url: str) -> httpx.Response | None:
    """Fetch `url` by the address Google's DNS gives. The certificate is still checked for the real host name, so a wrong address cannot pass."""
    host = (urlparse(url).hostname or "").lower()
    if host not in DOH_HOSTS:
        return None
    ip = doh_lookup(host)
    if not ip:
        return None
    try:
        return c.get(str(httpx.URL(url).copy_with(host=ip)), headers={"Host": host}, extensions={"sni_hostname": host})
    except httpx.HTTPError:
        return None


def resolve(url: str, client: httpx.Client | None = None, tries: int = 3, wait: float = 1.0) -> tuple[Pin | None, str]:
    """Follow a Maps link to its coordinates. Returns (pin, note); the note says why when there is no pin.
    A dropped connection is retried a few times (about a fifth of real short links failed once and worked on the next try)."""
    url = (url or "").strip()
    direct = coords_in(url)
    if direct:
        return direct, ""
    if (urlparse(url).hostname or "").lower() in _NOT_PIN_HOSTS:
        return None, (f"{NOT_A_PIN}: a Google 'share' or business-page link opens a search result or a website, with no location in it. "
                      "Ask the sender for the Google Maps location pin")
    if not _host_ok(url):
        return None, "Not a Google Maps link"
    own = client is None
    c = client or httpx.Client(timeout=8.0, follow_redirects=False, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "en-IN,en;q=0.9"})
    try:
        cur = url
        for _ in range(_MAX_HOPS):
            if not _host_ok(cur):
                return None, "The link leads away from Google Maps"
            r = _get_via_doh(c, cur)
            for attempt in range(max(1, tries) if r is None else 0):
                try:
                    r = c.get(cur)
                    break
                except httpx.HTTPError as e:
                    if attempt + 1 >= max(1, tries):
                        return None, f"Could not open the link ({type(e).__name__})"
                    time.sleep(wait * (attempt + 1))
            assert r is not None
            loc = r.headers.get("location")
            if r.status_code in (301, 302, 303, 307, 308) and loc:
                nxt = str(httpx.URL(cur).join(loc))
                p = coords_in(nxt)
                if p:
                    return p, ""
                cur = nxt
                continue
            # The page itself must not be searched for coordinates: it only holds Google's own starting view (the middle of Chennai),
            # which was once taken for the place. A link to a named place shows its spot only after the map has loaded.
            p = coords_in(str(r.url) if hasattr(r, "url") else cur) or (in_browser(cur) if own else None)
            return (p, "") if p else (None, "The link opened but showed no exact location")
        return None, "Too many redirects"
    finally:
        if own:
            c.close()


_browser_lock = threading.Lock()  # one at a time: a browser is heavy
BROWSER_WAIT_S = 20


def in_browser(url: str) -> Pin | None:
    """Open a Maps address the way a person does and read the exact spot (!3d..!4d..) the map puts into the address bar."""
    from .browser import browser_session

    if not _host_ok(url):
        return None
    with _browser_lock:
        try:
            with browser_session() as (_b, _c, page):
                page.route("**/*", lambda r: r.abort() if r.request.resource_type in ("image", "font", "media") else r.continue_())
                page.goto(url, wait_until="domcontentloaded", timeout=BROWSER_WAIT_S * 1000)
                end = time.time() + BROWSER_WAIT_S
                while time.time() < end:
                    m = _PATTERNS[0].search(unquote(page.url))
                    if m:
                        return _make(float(m.group(1)), float(m.group(2)), "link")
                    page.wait_for_timeout(300)
        except Exception:  # noqa: BLE001 - no browser, no network, a changed page: then the location is simply not known
            return None
    return None


def pin_for(text: str, client: httpx.Client | None = None) -> tuple[Pin | None, str, str]:
    """From free text: (pin, the link used, note). Typed coordinates first, then the first Maps link that resolves."""
    p = coords_typed(text)
    if p:
        return p, "", ""
    note = ""
    for link in find_links(text):
        pin, why = resolve(link, client)
        if pin:
            return pin, link, ""
        note = why
    return None, (find_links(text) or [""])[0], note


def as_dict(p: Pin | None) -> dict[str, Any] | None:
    return None if p is None else {"lat": p.lat, "lon": p.lon, "source": p.source, "in_tn": p.in_tn}
