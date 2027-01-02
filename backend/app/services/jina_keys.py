"""The Jina keys, used strictly in order: JINA_API_KEY_1, then JINA_API_KEY_2 once 1 has no credit left, and so on. There can be gaps and as
many as you like; JINA_API_KEY without a number comes last. A key that gets credit again is used again.

Only trouble with the key itself moves on to the next one: no credit (402) or not accepted (401). Too many requests at once, a slow answer or a
page that does not open say nothing about the key, so those never use up the next one.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import env
from . import lead_log

CHECK_EVERY_S = 30 * 60   # how often the tokens left are read from Jina; asking is free
CHECK_EMPTY_S = 5 * 60    # ...when no key works, so that new credit is noticed soon
CHECK_AGAIN_S = 60        # ...and at most this often when a search finds no working key
USED_UP, REFUSED = "used_up", "refused"


@dataclass
class _State:
    left: int | None = None  # tokens left at the last check
    trouble: str = ""        # "" = works | USED_UP | REFUSED
    checked: float = 0.0


_states: dict[str, _State] = {}
_lock = threading.Lock()
_checking = threading.Lock()
_last_check = 0.0


def _state(key: str) -> _State:
    return _states.setdefault(key, _State())


def usable() -> list[tuple[str, str]]:
    """(name, key) of every key that works as far as we know, in the order they are used."""
    with _lock:
        return [(n, k) for n, k in env().jina_keys if not _state(k).trouble]


def _set(found: list[tuple[str, str, str, int | None]], checked: bool) -> None:
    """Keeps what was found out about keys, (name, key, trouble, tokens left) each, and tells every change once in the Activity log."""
    changed: list[tuple[str, str]] = []
    with _lock:
        for name, key, trouble, left in found:
            st = _state(key)
            if st.trouble != trouble:
                changed.append((name, trouble))
            st.trouble, st.left = trouble, left
            if checked:
                st.checked = time.time()
    now_used = next((n for n, _ in usable()), "")
    for name, trouble in changed:
        if not trouble:
            lead_log.log("system", f"{name} works again. {now_used} is used now", "ok")
            continue
        what = f"{name} has no Jina credit left" if trouble == USED_UP else f"{name} is not accepted by Jina"
        lead_log.log("system", f"{what}. {now_used} is used now" if now_used else f"{what}, and no other Jina key works. Website prices wait for new credit or another key",
                     "warn" if now_used else "error")


def ask(get: Callable[[str], httpx.Response], key_codes: tuple[int, ...] = (401,), transport: httpx.BaseTransport | None = None) -> httpx.Response | None:
    """One request with the first key that works. `get(key)` sends it; `key_codes` are the answers that mean "this key is not accepted".
    None = no key works."""
    keys = usable()
    if not keys and env().jina_keys and time.time() - _last_check > CHECK_AGAIN_S:
        check(transport)
        keys = usable()
    for name, key in keys:
        r = get(key)
        if r.status_code == 402:
            _set([(name, key, USED_UP, 0)], False)
        elif r.status_code in key_codes:
            _set([(name, key, REFUSED, None)], False)
        else:
            return r
    return None


def _look(key: str, transport: httpx.BaseTransport | None) -> tuple[str, int | None] | None:
    """(trouble, tokens left) from Jina's own start page, which names the balance of the key it is asked with. None = could not find out."""
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0, connect=8.0), transport=transport) as c:
            r = c.get("https://r.jina.ai/", headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
        if r.status_code == 401:
            return REFUSED, None
        if r.status_code == 402:
            return USED_UP, 0
        if r.status_code != 200:
            return None
        left = (r.json().get("data") or {}).get("balanceLeft")
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    if isinstance(left, bool) or not isinstance(left, (int, float)):
        return "", None  # the page no longer says it: the next search with this key finds out
    return (USED_UP if left <= 0 else ""), int(left)


def check(transport: httpx.BaseTransport | None = None) -> None:
    """Reads the tokens left of every key. Costs nothing. What cannot be found out stays as it was."""
    global _last_check
    keys = env().jina_keys
    if not keys or not _checking.acquire(blocking=False):
        return
    try:
        with ThreadPoolExecutor(min(5, len(keys))) as ex:
            seen = list(ex.map(lambda nk: _look(nk[1], transport), keys))
        _set([(name, key, *got) for (name, key), got in zip(keys, seen) if got is not None], True)
        _last_check = time.time()
    finally:
        _checking.release()


def check_if_due() -> None:
    """For the background loop."""
    if env().jina_keys and time.time() - _last_check > (CHECK_EVERY_S if usable() else CHECK_EMPTY_S):
        check()


def no_key_works() -> str:
    """Technical words for "every key was tried"; plain.web turns them into a sentence. Empty when a key works or there is none."""
    keys = env().jina_keys
    if not keys or usable():
        return ""
    with _lock:
        code = 402 if any(_state(k).trouble == USED_UP for _, k in keys) else 401
    return f"HTTP {code}" + (f" with all {len(keys)} keys" if len(keys) > 1 else "")


def status() -> list[dict[str, Any]]:
    """For the Data page, in the order the keys are used. Never holds a key, only its name."""
    first = next(iter(usable()), ("", ""))[1]
    with _lock:
        return [{"name": n, "left": _state(k).left, "state": _state(k).trouble or ("in_use" if k == first else "ready"), "checked_at": _state(k).checked or None}
                for n, k in env().jina_keys]
