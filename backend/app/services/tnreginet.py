"""TNREGINET free "View EC" automation (Playwright, sync API, run in a worker thread).

Everything is automated except the CAPTCHA: the image is handed to `ask_captcha`, which queues it
for a person to type in the web UI. The worker never tries to solve or bypass it.
"""
from __future__ import annotations

import base64
import contextlib
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from playwright.sync_api import BrowserContext, Locator, Page

from . import ec_dates as D
from .browser import browser_session

PORTAL = "https://tnreginet.gov.in/portal/"
EC_MENU_JS = (
    'menuAct("webHP?requestType=ApplicationRH&actionVal=openEncumbranceCertSearch'
    '&screenId=8400001&scenarioId=2&menuCode=8400010&auditUSFlag=true")'
)
_OPTION_RE = re.compile(r"<option value='([^']*)'>([^<]*)</option>")


class PortalError(RuntimeError):
    pass


@dataclass
class CaptchaAnswer:
    action: str  # answer | refresh | skip | cancel | renew (the picture is too old) | late (nobody typed it)
    text: str = ""


@dataclass
class ECRunSpec:
    zone: str
    district: str
    sro: str
    items: list[dict[str, str]]  # [{village, survey, sub}]
    start_date: str  # dd-Mon-yyyy
    end_date: str
    village_type: str = "registration"


@dataclass
class ECRunOptions:
    out_dir: Path
    basename: str
    headless: bool = True
    timeout_s: int = 90
    captcha_retries: int = 3
    reopen_pause_s: float = 30  # between tries to open the form again for a CAPTCHA that waited too long


@dataclass
class ECRunResult:
    status: str  # done | empty | failed | skipped | cancelled | too_many | limit (no more searches today)
    message: str = ""
    pdf_path: str = ""
    html_path: str = ""
    debug: list[str] = field(default_factory=list)
    start_used: str = ""
    end_used: str = ""


def survey_no(item: dict[str, str]) -> str:
    """{survey: 91, sub: 3} -> '91/3', the way people write it."""
    return f"{item['survey']}/{item['sub']}" if item.get("sub") else str(item["survey"])


# ---------------------------------------------------------------- option matching
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def best_option(options: list[tuple[str, str]], wanted: str, cutoff: float = 0.8) -> tuple[str, str] | None:
    w = _norm(wanted)
    if not w:
        return None
    cands = [(v, l) for v, l in options if v not in ("-1", "") and _norm(l)]
    for v, l in cands:
        if _norm(l) == w:
            return v, l
    for v, l in cands:  # 'Thayur' vs 'Thayur-B'
        n = _norm(l)
        if n.startswith(w) or w.startswith(n):
            return v, l
    scored = sorted(((SequenceMatcher(None, w, _norm(l)).ratio(), v, l) for v, l in cands), reverse=True)
    if scored and scored[0][0] >= cutoff:
        return scored[0][1], scored[0][2]
    return None


def parse_options(html: str) -> list[tuple[str, str]]:
    return [(v, l.strip()) for v, l in _OPTION_RE.findall(html)]


def read_options(page: Page, sel: str) -> list[tuple[str, str]]:
    return page.eval_on_selector(sel, "s=>[...s.options].map(o=>[o.value,o.text.trim()])")


# ---------------------------------------------------------------- portal navigation
def open_ec_form(page: Page, timeout_ms: int = 60000, attempts: int = 3, log: Callable[[str], None] | None = None) -> None:
    """The portal sometimes drops a connection or stalls under load: retry with a short back-off."""
    for i in range(1, attempts + 1):
        try:
            return _open_ec_form_once(page, timeout_ms)
        except Exception as e:  # noqa: BLE001
            if i == attempts:
                raise PortalError(f"TNREGINET did not respond after {attempts} tries ({str(e).splitlines()[0][:90]})") from None
            if log:
                log(f"Portal busy, retrying ({i}/{attempts - 1})")
            time.sleep(4 * i)


def _open_ec_form_once(page: Page, timeout_ms: int = 60000) -> None:
    page.goto(PORTAL, wait_until="domcontentloaded", timeout=timeout_ms)
    page.wait_for_function("typeof changeLanguage==='function'", timeout=timeout_ms)
    page.evaluate("changeLanguage('en')")
    page.wait_for_url(re.compile(r"UserLocaleID=en"), timeout=timeout_ms)
    page.wait_for_load_state("load", timeout=timeout_ms)
    page.wait_for_function("typeof menuAct==='function'", timeout=timeout_ms)
    page.evaluate(EC_MENU_JS)
    page.wait_for_selector("#cmb_Zone", state="attached", timeout=timeout_ms)
    page.wait_for_function("document.querySelector('#cmb_Zone').options.length>1", timeout=timeout_ms)
    dismiss_popups(page)


def dismiss_popups(page: Page) -> None:
    with contextlib.suppress(Exception):
        page.locator("button.close, .modal .close, [aria-label=Close], .modal-header .btn-close").first.click(timeout=2500)
    page.evaluate(
        "()=>document.querySelectorAll('.modal-backdrop').forEach(e=>e.style.display='none')"
    )


def _select_when_ready(page: Page, sel: str, wanted: str, timeout_s: int, what: str) -> str:
    end = time.time() + timeout_s
    last: list[tuple[str, str]] = []
    while time.time() < end:
        last = read_options(page, sel)
        hit = best_option(last, wanted)
        if hit:
            page.select_option(sel, value=hit[0])
            return hit[1]
        page.wait_for_timeout(500)
    sample = ", ".join(l for _, l in last[1:12])
    raise PortalError(f"{what} '{wanted}' not found on the portal. Available: {sample or 'none loaded'}")


def _survey_rows(page: Page) -> int:
    return page.evaluate(
        """()=>{const t=[...document.querySelectorAll('table')].find(t=>t.offsetWidth&&/Survey No\\./.test(t.innerText)&&/Action/.test(t.innerText));
        return t? t.querySelectorAll('tr').length : 0}"""
    )


def _inline_alerts(page: Page) -> str:
    return page.evaluate(
        """()=>[...document.querySelectorAll('.alertmsg,.error,.alert,[class*=err]')].filter(e=>e.offsetWidth&&e.innerText.trim()).map(e=>e.innerText.trim()).join(' | ')"""
    )


_FETCH_WINDOWS_JS = """async (sroId)=>{
  const csrf=document.querySelector('input[name=_csrf]').value;
  const r=await fetch(`webHP?requestType=ApplicationRH&actionVal=fetchVillageData&screenId=8400001&sroId=${sroId}&_csrf=${csrf}`,
    {method:'POST',headers:{'X-Requested-With':'XMLHttpRequest'}});
  const t=await r.text(); return t.split('#')[1]||t;
}"""
_READ_DATES_JS = """()=>({start:document.getElementById('txt_PeriodStartDt').value, end:document.getElementById('txt_PeriodEndDt').value,
  aFrom:(document.getElementById('incRegDateFrom')||{}).innerText||'', aTo:(document.getElementById('incRegDateTo')||{}).innerText||''})"""
# NB: no synthetic "change"/"blur" events: those fire a legacy validator on the portal with a hard-coded 29-Dec-2017 limit.
# Setting the value and calling the portal's own validators is exactly what picking from its calendar does.
_SET_DATES_JS = """([s,e])=>{document.getElementById('txt_PeriodStartDt').value=s; document.getElementById('txt_PeriodEndDt').value=e;
  if(typeof validateFromDate==='function') validateFromDate(); if(typeof validateToDate==='function') validateToDate();}"""


def fetch_windows(page: Page) -> D.Windows:
    """The portal's own 'EC data available periods' for every village of the selected office."""
    sro_id = (page.eval_on_selector("#cmb_SroName", "s=>s.value") or "").split(":")[0]
    if not sro_id or sro_id == "-1":
        return {}
    try:
        return D.parse_availability(page.evaluate(_FETCH_WINDOWS_JS, sro_id))
    except Exception:  # noqa: BLE001  (the corrections loop below still catches a bad range)
        return {}


def apply_dates(page: Page, start: date, end: date, log: Callable[[str], None]) -> tuple[date, date]:
    """Type the dates, then obey the portal's own messages (on or before / on or after / future date) until it accepts them."""
    last = ""
    for _ in range(5):
        page.evaluate(_SET_DATES_JS, [D.fmt(start), D.fmt(end)])
        page.wait_for_timeout(600)
        got = page.evaluate(_READ_DATES_JS)
        alerts = f"{got['aFrom']} {got['aTo']}".strip()
        if got["start"] and got["end"] and not alerts:
            return D.parse(got["start"]) or start, D.parse(got["end"]) or end
        lim = D.alert_limits(alerts)
        last = alerts or "the date field was cleared"
        if lim["before"] and lim["before"] < end:
            end = lim["before"]
        elif lim["future"] or (not got["end"] and not lim["before"]):
            end = D.step_back(end)
        if lim["after"] and lim["after"] > start:
            start = lim["after"]
        if start > end:
            break
        log(f"Portal adjusted the period: {last[:90]}")
    raise PortalError(f"The portal rejected the EC dates: {last[:160]}")


def verify_form_ready(page: Page, expected_surveys: int) -> None:
    """Never ask a person for a CAPTCHA while the form is invalid."""
    got = page.evaluate(_READ_DATES_JS)
    problems = []
    if not got["start"] or not got["end"]:
        problems.append("a date field is empty")
    if f"{got['aFrom']} {got['aTo']}".strip():
        problems.append(f"{got['aFrom']} {got['aTo']}".strip())
    if _survey_rows(page) - 1 < expected_surveys:
        problems.append("a survey number is missing from the list")
    if problems:
        raise PortalError("Form not ready: " + "; ".join(problems))


def fill_form(page: Page, spec: ECRunSpec, timeout_s: int, log: Callable[[str], None]) -> tuple[date, date, list[str]]:
    if spec.village_type == "revenue":
        page.evaluate("()=>document.querySelector('#REVENUE_VILLAGE').click()")
        page.wait_for_timeout(800)
    zone = _select_when_ready(page, "#cmb_Zone", spec.zone, timeout_s, "Zone")
    dist = _select_when_ready(page, "#cmb_District", spec.district, timeout_s, "District")
    sro = _select_when_ready(page, "#cmb_SroName", spec.sro, timeout_s, "Sub Registrar Office")
    log(f"Portal selection: {zone} > {dist} > {sro}")
    windows = fetch_windows(page)
    for it in spec.items:
        before = _survey_rows(page)
        _select_when_ready(page, "#cmb_Village", it["village"], timeout_s, "Village")
        page.fill("#txt_SurveyNo", str(it["survey"]))
        page.fill("#txt_SubDivisionNo", str(it.get("sub") or ""))
        page.click("#btn_AddSurvey")
        try:
            page.wait_for_function(
                f"""()=>{{const t=[...document.querySelectorAll('table')].find(t=>t.offsetWidth&&/Survey No\\./.test(t.innerText)&&/Action/.test(t.innerText));
                return t && t.querySelectorAll('tr').length>{before}}}""",
                timeout=8000,
            )
        except Exception:  # noqa: BLE001
            raise PortalError(f"Could not add survey {survey_no(it)} ({it['village']}): {_inline_alerts(page) or 'no confirmation from portal'}") from None
        log(f"Added {it['village']} / survey {survey_no(it)}")
    # dates last (the form clears them whenever a survey is added), fitted to the portal's data window for these villages
    want_start = D.parse(spec.start_date) or D.PORTAL_MIN
    want_end = D.parse(spec.end_date) or (date.today() - timedelta(days=1))
    win = D.clamp_window(want_start, want_end, [i["village"] for i in spec.items], windows)
    for n in win.notes:
        log(n)
    start, end = apply_dates(page, win.start, win.end, log)
    verify_form_ready(page, len(spec.items))
    log(f"EC period {D.fmt(start)} to {D.fmt(end)}")
    return start, end, win.notes


def captcha_png(page: Page, timeout_ms: int = 15000) -> bytes:
    page.wait_for_function(
        "(()=>{const i=document.querySelector('#captcha'); return !!i && i.complete && i.naturalWidth>0})()", timeout=timeout_ms
    )
    return page.locator("#captcha").screenshot()


def refresh_captcha(page: Page) -> None:
    old = page.get_attribute("#captcha", "src")
    page.click("#refresh")
    with contextlib.suppress(Exception):
        page.wait_for_function(
            "(o)=>document.querySelector('#captcha').getAttribute('src')!==o", arg=old, timeout=8000
        )
    page.wait_for_timeout(400)


def _clear_stale_messages(page: Page) -> None:
    page.evaluate(
        """()=>{for(const e of document.querySelectorAll('*')){ if(e.children.length===0 && /valid captcha/i.test(e.textContent||'')) e.textContent=''; }}"""
    )


_RESULT_RE = re.compile(r"certificate of encumbrance", re.I)  # legacy: certificate rendered as HTML
_NO_DOCS_RE = re.compile(r"no documents registered|no (?:records?|data|encumbrances?|documents?) (?:found|available|exist)", re.I)
_ACK_RE = re.compile(r"pdf has been generated successfully", re.I)
# "Number of Schedules for provided search criteria is more than 200. Please provide the email address and EC pdf will be sent on the same."
TOO_MANY_RE = re.compile(r"schedules.{0,60}more than\s*\d+|encumbrance certificate will be sent to the provided e-?mail|அதிகபட்ச\s+எண்ணிக்கை", re.I | re.S)
NO_DATA_RE = re.compile(r"no digiti[sz]ed data", re.I)  # the village's registers were never put on the computer
LIMIT_RE = re.compile(r"maximum limit of\s*(\d+)\s*requests?", re.I)
NETWORK_RE = re.compile(r"\bhttp error\b", re.I)
NO_DATA = "No portal data: this village has no computer records on the portal"  # starts like the other 'No portal data' results
PDF_LINK = 'a[href*="actionVal=dwnLoadPdf"]'


def _page_text(pg: Page) -> str:
    """Visible text of the page and of any frame in it."""
    parts: list[str] = []
    for fr in pg.frames:
        try:
            parts.append(fr.inner_text("body", timeout=2000))
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(parts)


def _portal_dialog(pg: Page) -> tuple[str, "Locator"] | None:
    """The portal's own modal messages ('smoke' alerts) with an Ok button, e.g. the data-availability confirmation."""
    try:
        d = pg.locator(".smoke-base.smoke-visible")
        if d.count() == 0:
            return None
        text = " ".join(d.first.inner_text(timeout=1500).split())
        return re.sub(r"\s*Ok$", "", text).strip(), d.first.locator(".dialog-buttons button").first
    except Exception:  # noqa: BLE001
        return None


def _wait_outcome(
    page: Page, ctx: BrowserContext, timeout_s: int, cancelled: Callable[[], bool], downloads: list,
    log: Callable[[str], None] | None = None, seen: list[str] | None = None,
) -> tuple[str, Page | None]:
    """After Search: press Ok on the portal's dialog at once, then wait for what the real portal does next:
    'pdf'   the Acknowledgement page with the 'Click here to download PDF' link (documents were found)
    'empty' 'No Documents registered during the Search Period.'
    'too_many' more than 200 entries: the portal only offers to email them (the caller searches shorter periods instead)
    'no_data' the village is not on the computer, 'limit' the day's searches are used up, 'network' the portal's own connection failed
    'captcha_invalid', 'cancel', or 'timeout'."""
    end = time.time() + timeout_s
    while time.time() < end:
        if cancelled():
            return "cancel", None
        if downloads:
            return "download", None
        dlg = _portal_dialog(page)
        if dlg:
            text, button = dlg
            with contextlib.suppress(Exception):
                button.click(timeout=3000)  # confirm immediately: this is what moves the portal on to the acknowledgement
            if seen is not None:
                seen.append(text)
            if re.search(r"captcha", text, re.I):
                return "captcha_invalid", page
            if _NO_DOCS_RE.search(text):
                return "empty", page
            if TOO_MANY_RE.search(text):
                return "too_many", page
            if log:
                log(f"Portal: {text[:140]}")
            for rx, outcome in ((NO_DATA_RE, "no_data"), (LIMIT_RE, "limit"), (NETWORK_RE, "network")):
                if rx.search(text):
                    return outcome, page
            continue
        for pg in reversed(ctx.pages):
            with contextlib.suppress(Exception):
                if pg.locator(PDF_LINK).count():
                    return "pdf", pg
            txt = _page_text(pg)
            if not txt:
                continue
            if pg is page and re.search(r"valid captcha", txt, re.I):
                return "captcha_invalid", pg
            if _RESULT_RE.search(txt) and re.search(r"Document No|Sr\.|Nature", txt, re.I):
                return "result", pg
            if pg is page and _NO_DOCS_RE.search(txt):
                return "empty", pg
            if pg is page and TOO_MANY_RE.search(txt):
                return "too_many", pg
        time.sleep(0.3)
    return "timeout", page


def _download_pdf(ctx: BrowserContext, pg: Page, target: Path) -> Path:
    """Fetch the portal-generated EC through the same browser session (the link is bound to it) and verify it is a PDF."""
    href = pg.locator(PDF_LINK).first.get_attribute("href")
    url = pg.evaluate("(h)=>new URL(h, document.baseURI).href", href)
    r = ctx.request.get(url, timeout=60000)
    body = r.body()
    if not r.ok or not body.startswith(b"%PDF"):
        raise PortalError(f"The portal's PDF link did not return a PDF (HTTP {r.status}, {len(body)} bytes)")
    target.write_bytes(body)
    return target


def _isolate_result(pg: Page) -> None:
    """Hide everything except the EC block so the printed PDF is just the certificate."""
    pg.evaluate(
        """()=>{
          const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
          let n, el=null;
          while((n=walker.nextNode())){ if(/certificate of encumbrance/i.test(n.nodeValue)){ el=n.parentElement; break; } }
          if(!el) return;
          while(el && el!==document.body && !el.querySelector('table')) el=el.parentElement;
          let cur=el;
          while(cur && cur!==document.body){ for(const c of cur.parentElement.children){ if(c!==cur) c.style.display='none'; } cur=cur.parentElement; }
        }"""
    )


def _print_pdf(ctx: BrowserContext, pg: Page) -> bytes:
    cdp = ctx.new_cdp_session(pg)
    res = cdp.send(
        "Page.printToPDF",
        {"printBackground": True, "paperWidth": 8.27, "paperHeight": 11.69, "marginTop": 0.4, "marginBottom": 0.4,
         "marginLeft": 0.3, "marginRight": 0.3},
    )
    return base64.b64decode(res["data"])


# ---------------------------------------------------------------- main entry
def run_ec_search(
    spec: ECRunSpec,
    opts: ECRunOptions,
    ask_captcha: Callable[[bytes, int], CaptchaAnswer],
    log: Callable[[str], None],
    cancelled: Callable[[], bool],
) -> ECRunResult:
    used: dict[str, str] = {}
    res = _run_ec_search(spec, opts, ask_captcha, log, cancelled, used)
    res.start_used, res.end_used = used.get("start", ""), used.get("end", "")
    return res


def _open_and_fill(page: Page, spec: ECRunSpec, opts: ECRunOptions, log: Callable[[str], None]) -> tuple[date, date]:
    open_ec_form(page, opts.timeout_s * 1000, log=log)
    start, end, _notes = fill_form(page, spec, min(opts.timeout_s, 30), log)
    return start, end


def _start_again(ctx: BrowserContext, page: Page, spec: ECRunSpec, opts: ECRunOptions, log: Callable[[str], None], cancelled: Callable[[], bool],
                 tries: int = 3) -> tuple[date, date]:
    """Open the form as if for the first time (without the old, maybe expired session). A portal that is down for a moment gets a few tries."""
    quiet = lambda _m: None  # noqa: E731 - the same lines are already in the log
    for i in range(1, tries + 1):
        try:
            for other in [p for p in ctx.pages if p is not page]:
                other.close()
            ctx.clear_cookies()
            return _open_and_fill(page, spec, opts, quiet)
        except D.NoDataWindow:
            raise
        except Exception:  # noqa: BLE001
            if i == tries or cancelled():
                raise
            log("The portal did not open. Trying again shortly")
            until = time.time() + opts.reopen_pause_s
            while time.time() < until and not cancelled():
                time.sleep(0.5)
    raise PortalError("TNREGINET did not respond")  # not reached


def _run_ec_search(
    spec: ECRunSpec,
    opts: ECRunOptions,
    ask_captcha: Callable[[bytes, int], CaptchaAnswer],
    log: Callable[[str], None],
    cancelled: Callable[[], bool],
    used: dict[str, str],
) -> ECRunResult:
    opts.out_dir.mkdir(parents=True, exist_ok=True)
    timeout_ms = opts.timeout_s * 1000
    downloads: list[Path] = []
    with browser_session(headless=opts.headless) as (_browser, ctx, page):
        page.set_default_timeout(timeout_ms)
        page.on("dialog", lambda d: (log(f"Portal says: {d.message}"), d.accept()))
        page.on("download", lambda dl: downloads.append(_save_download(dl, opts)))
        try:
            log("Opening TNREGINET")
            try:
                start, end = _open_and_fill(page, spec, opts, log)
            except D.NoDataWindow as e:
                return ECRunResult("empty", f"No portal data for this period: {e}")
            used["start"], used["end"] = D.fmt(start), D.fmt(end)
            attempt = 0
            while attempt < opts.captcha_retries:
                if cancelled():
                    return ECRunResult("cancelled", "Cancelled")
                attempt += 1
                try:  # after a rejected CAPTCHA the portal may have cleared the dates: never ask for a code on an invalid form
                    verify_form_ready(page, len(spec.items))
                except PortalError:
                    apply_dates(page, start, end, log)
                    verify_form_ready(page, len(spec.items))
                png = captcha_png(page)
                while True:
                    ans = ask_captcha(png, attempt)
                    if ans.action == "refresh":
                        refresh_captcha(page)
                        png = captcha_png(page)
                        continue
                    if ans.action == "renew":  # nothing was typed, so this is not an attempt
                        log("The CAPTCHA waited too long. Opening the portal again for a new one")
                        start, end = _start_again(ctx, page, spec, opts, log, cancelled)
                        png = captcha_png(page)
                        continue
                    break
                if ans.action == "cancel":
                    return ECRunResult("cancelled", "Cancelled while waiting for CAPTCHA")
                if ans.action == "skip":
                    return ECRunResult("skipped", "CAPTCHA skipped by user")
                if ans.action == "late":
                    return ECRunResult("skipped", "Nobody typed the CAPTCHA in time")
                page.fill("#txt_Captcha", ans.text.strip())
                _clear_stale_messages(page)
                page.click("#btn_SearchDoc")
                log("Search submitted")
                dialogs: list[str] = []
                outcome, pg = _wait_outcome(page, ctx, opts.timeout_s, cancelled, downloads, log, dialogs)
                if outcome == "cancel":
                    return ECRunResult("cancelled", "Cancelled")
                if outcome == "captcha_invalid":
                    log("CAPTCHA was rejected — queuing a fresh one")
                    with contextlib.suppress(Exception):
                        refresh_captcha(page)
                    continue
                if outcome == "network" and attempt < opts.captcha_retries:
                    log("The portal's connection failed. Opening it again for a new CAPTCHA")
                    start, end = _start_again(ctx, page, spec, opts, log, cancelled)
                    continue
                if outcome == "no_data":
                    places = list(dict.fromkeys(i["village"] for i in spec.items))
                    if len(places) > 1:  # the others may well have records: they need a search without this one
                        named = next((v for v in places if dialogs and _norm(v) in _norm(dialogs[-1])), "one of the villages")
                        return ECRunResult("failed", f"The portal has no computer records for {named}. Take it out of the plan and run again")
                    return ECRunResult("empty", NO_DATA)
                if outcome == "limit":
                    m = LIMIT_RE.search(dialogs[-1]) if dialogs else None
                    return ECRunResult("limit", f"The portal's limit of {m.group(1) if m else 100} searches a day is used up. Run it again tomorrow")
                if outcome == "pdf" and pg is not None:
                    path = _download_pdf(ctx, pg, opts.out_dir / f"{opts.basename}.pdf")
                    log(f"EC PDF downloaded ({path.stat().st_size // 1024} KB)")
                    return ECRunResult("done", "EC PDF downloaded from the portal", pdf_path=str(path))
                if outcome == "download":
                    return ECRunResult("done", "EC downloaded", pdf_path=str(downloads[0]))
                if outcome == "empty":
                    return ECRunResult("empty", "No documents registered for these surveys in the searched period")
                if outcome == "too_many":
                    return ECRunResult("too_many", "More than 200 entries: the portal only sends those by email")
                if outcome == "result" and pg is not None:
                    html_path = opts.out_dir / f"{opts.basename}.html"
                    html_path.write_text(pg.content(), encoding="utf-8")
                    _isolate_result(pg)
                    pdf_path = opts.out_dir / f"{opts.basename}.pdf"
                    pdf_path.write_bytes(_print_pdf(ctx, pg))
                    return ECRunResult("done", "EC retrieved", pdf_path=str(pdf_path), html_path=str(html_path))
                dbg = _debug_dump(page, opts, "timeout")
                said = (dialogs[-1] if dialogs else "") or _inline_alerts(page)
                if said.lower().startswith("data availability"):
                    said = ""  # only its usual notice, not a reason
                hint = f" The portal says: {said[:140]}" if said else ""
                return ECRunResult("failed", f"The portal did not return the EC after the search.{hint} (debug files saved)", debug=dbg)
            return ECRunResult("failed", f"CAPTCHA rejected {opts.captcha_retries} times")
        except PortalError as e:
            return ECRunResult("failed", str(e), debug=_debug_dump(page, opts, "portal"))
        except Exception as e:  # noqa: BLE001
            return ECRunResult("failed", f"{type(e).__name__}: {str(e)[:240]}", debug=_debug_dump(page, opts, "error"))


def _save_download(dl, opts: ECRunOptions) -> Path:
    target = opts.out_dir / f"{opts.basename}.pdf"
    dl.save_as(str(target))
    return target


def _debug_dump(page: Page, opts: ECRunOptions, tag: str) -> list[str]:
    files: list[str] = []
    with contextlib.suppress(Exception):
        p = opts.out_dir / f"{opts.basename}_{tag}.png"
        page.screenshot(path=str(p), full_page=True)
        files.append(str(p))
    with contextlib.suppress(Exception):
        h = opts.out_dir / f"{opts.basename}_{tag}.html"
        h.write_text(page.content(), encoding="utf-8")
        files.append(str(h))
    return files
