"""PlotWise's own web search (SearXNG + Crawl4AI, see search/): started when it is needed, stopped when nobody asked it anything for a while,
so it takes no memory in between. It runs on this computer only, needs no key and costs nothing per search."""
from __future__ import annotations

import atexit
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from ..config import ROOT

HOME = Path(os.environ.get("PLOTWISE_SEARCH_HOME") or ROOT / "data" / "search")
PORT = int(os.environ.get("PLOTWISE_SEARCH_PORT", "18898"))
BASE = f"http://127.0.0.1:{PORT}"
START_S = 75      # a cold start (a browser and SearXNG) takes 5 to 30 s
IDLE_S = 10 * 60
FAIL_REST_S = 5 * 60  # after a failed start it is not tried again for this long

_lock = threading.Lock()
_child: subprocess.Popen | None = None
_used = 0.0
_failed: tuple[float, str] = (0.0, "")


class OwnSearchError(RuntimeError):
    pass


def installed() -> bool:
    return (HOME / "ready").exists()


def _answers() -> bool:
    try:
        return httpx.get(BASE + "/stats", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


def _start() -> subprocess.Popen:
    py = HOME / "venv-crawl4ai" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    log = open(HOME / "service.log", "w", encoding="utf-8")  # noqa: SIM115 - open as long as the service runs
    keep = ("PATH", "HOME", "LANG", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROGRAMDATA")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}  # it opens strangers' pages: none of PlotWise's keys are passed on
    env |= {"PYTHONUTF8": "1", "PLOTWISE_SEARCH_HOME": str(HOME), "PLAYWRIGHT_BROWSERS_PATH": str(HOME / "browsers"),
            "CRAWL4_AI_BASE_DIRECTORY": str(HOME / "crawl4ai"), "CRAWL4AI_NO_CLOUD_NOTICE": "1"}
    return subprocess.Popen([str(py), str(ROOT / "search" / "service.py"), str(PORT)], cwd=HOME, stdout=log, stderr=log, stdin=subprocess.DEVNULL, env=env, start_new_session=True)


def _ensure() -> None:
    """Starts the service when it is not running and waits until it answers."""
    global _child, _used, _failed
    with _lock:
        _used = time.time()
        if _child is not None and _child.poll() is None:
            return
        if not installed():
            raise OwnSearchError("our own search is not installed on this computer")
        if time.time() - _failed[0] < FAIL_REST_S:
            raise OwnSearchError(_failed[1])
        _child = _start()
        end = time.time() + START_S
        while time.time() < end and _child.poll() is None:
            if _answers():
                _used = time.time()
                threading.Thread(target=_watch, args=(_child,), daemon=True, name="own-search-idle").start()
                return
            time.sleep(0.5)
        _failed = (time.time(), "our own search did not start")
        _kill(_child)
        _child = None
        raise OwnSearchError(_failed[1])


def _kill(child: subprocess.Popen) -> None:
    """Stops the service and what it started itself: SearXNG and the browser."""
    if child.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True, timeout=15)
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
            child.wait(8)
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            continue


def _watch(child: subprocess.Popen) -> None:
    while child.poll() is None:
        time.sleep(15)
        with _lock:
            if child is _child and time.time() - _used > IDLE_S:
                _kill(child)


def stop() -> None:
    with _lock:
        if _child is not None:
            _kill(_child)


atexit.register(stop)


def _get(path: str, params: dict[str, Any], timeout: float, transport: httpx.BaseTransport | None) -> dict[str, Any]:
    global _used
    if transport is None:
        _ensure()
    try:
        with httpx.Client(timeout=timeout, transport=transport) as c:
            r = c.get(BASE + path, params=params)
    except httpx.HTTPError as e:
        raise OwnSearchError(f"our own search did not answer ({type(e).__name__})") from e
    finally:
        _used = time.time()
    if r.status_code >= 400:
        raise OwnSearchError("the free search engines are refusing right now" if r.status_code == 503 else f"our own search failed: HTTP {r.status_code}")
    return r.json()


def search(query: str, site: str, n: int, transport: httpx.BaseTransport | None = None) -> list[dict[str, str]]:
    return _get("/search", {"q": query, "site": site, "n": n}, 45.0, transport).get("data") or []


def read(url: str, transport: httpx.BaseTransport | None = None) -> dict[str, Any]:
    """{"content": text or "", "blocked": True when the site refused us}"""
    return _get("/read", {"url": url}, 45.0, transport).get("data") or {}


def status() -> dict[str, Any]:
    running = _child is not None and _child.poll() is None
    out: dict[str, Any] = {"installed": installed(), "running": running, "error": _failed[1] if time.time() - _failed[0] < FAIL_REST_S else ""}
    if running:
        try:
            out["stats"] = httpx.get(BASE + "/stats", timeout=3).json()
        except (httpx.HTTPError, ValueError):
            pass
    return out
