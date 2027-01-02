"""What went wrong, in words for the person in front of the screen: what it is and what helps. The technical text goes to the server's log.

Each function returns a short phrase without a full stop, ready to stand after a colon ("Website prices could not be checked: ...").
"""
from __future__ import annotations

import logging
import re

from . import lead_log

_log = logging.getLogger("plotwise")


def gemini(e: Exception | str) -> str:
    """Why Gemini did not do its part. Google's answer is long and the part that matters can stand at its end, so pass the whole text."""
    why = getattr(e, "why", "")
    if why:
        return why
    t = str(e).lower()
    flat = re.sub(r"[\s_]", "", t)
    if "gemini_api_key is not set" in t:
        return "no Gemini key is set on the server (GEMINI_API_KEY)"
    if "perday" in flat:
        return "Gemini's limit for today is used up" + (" (the free plan allows few requests a day; billing on the Gemini key lifts that)" if "free" in t else " (it opens again tomorrow)")
    if re.search(r"\b429\b|resource_exhausted|too many requests", t):
        return "Gemini is being asked too fast (try again in a minute)"
    if re.search(r"api[ _]key[ _](?:not valid|invalid|expired)|\b40[13]\b|permission_denied|unauthenticated", t):
        return "the Gemini key is not accepted (put a working key on the server)"
    if re.search(r"\b404\b|is not found|not_found", t):
        return "the chosen Gemini model is not available (choose another one in Settings)"
    if re.search(r"\b50[0-4]\b|overloaded|unavailable|internal", t):
        return "Gemini is overloaded right now (try again in a few minutes)"
    if re.search(r"timed? ?out|connect|getaddrinfo|network|ssl", t):
        return "Gemini could not be reached (try again in a few minutes)"
    if re.search(r"empty reply|json|reply shape", t):
        return "Gemini's answer could not be used (try again)"
    return f"Gemini did not answer properly ({lead_log.safe(re.sub(r'^Gemini call failed: ', '', str(e)), 90)})"


def web(e: Exception | str) -> str:
    """Why the websites could not be read."""
    t = str(e)
    if isinstance(e, Exception) and (type(e).__name__ == "GeminiError" or "gemini" in t.lower()):
        return gemini(e)
    if t.startswith("Own search: "):
        return t.removeprefix("Own search: ")
    if "no web-search provider" in t:
        return "no search key is set on the server (JINA_API_KEY)"
    found = re.match(r"(Jina|Tavily|Serper|Brave)\b", t)
    name = found.group(1) if found else "search"
    http = re.search(r"HTTP (\d{3})", t)
    code = http.group(1) if http else ""
    if several := re.search(r"with all (\d+) keys", t):
        return (f"none of the {several.group(1)} {name} keys works, their credit is used up" if code == "402" else f"none of the {several.group(1)} {name} keys is accepted") + \
            f" (add credit, or add another {name} key on the server)"
    if code == "402" or "InsufficientBalance" in t:
        return f"the {name} credit is used up (add credit, or put a new {name} key on the server)"
    if code in ("401", "403"):
        return f"the {name} key is not accepted (put a working {name} key on the server)"
    if code == "429":
        return "too many website searches at once (try again in a few minutes)"
    if isinstance(e, str) or type(e).__name__ == "SearchError" or type(e).__module__.startswith("httpx"):
        return "the websites did not answer (try again in a few minutes)"
    return "the pages could not be read (try again)"


def run(e: Exception) -> str:
    """Why an analysis stopped. What is not known is said as such, with its technical name, so it can be passed on."""
    t, kind, home = str(e), type(e).__name__, type(e).__module__
    _log.warning("an analysis stopped: %s: %s", kind, t[:500])
    if kind in ("GeminiError", "SearchError") or home.startswith("httpx"):
        why = web(e)
        return why[:1].upper() + why[1:]
    if kind in ("PortalError", "PlotWiseError"):
        return t[:300]
    if home.startswith("playwright"):
        if "Executable doesn't exist" in t:
            return "The browser that opens the registration portal is not installed on the server"
        return "The registration portal did not answer in time. Press Retry"
    if "database is locked" in t:
        return "The server was busy saving something else. Press Retry"
    if "No space left" in t or "disk is full" in t:
        return "The server's disk is full"
    return f"Something went wrong inside PlotWise ({kind}: {' '.join(t.split())[:120]}). Press Retry. If it comes back, pass this text on"


class PlotWiseError(RuntimeError):
    """A reason we wrote ourselves: it is shown as it is."""
