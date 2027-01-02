"""Reproduces TNREGINET's post-CAPTCHA behaviour (observed live) in a real, offline browser:

  Search -> 'Data Availability Period...' dialog (needs Ok) -> either
     * 'No Documents registered during the Search Period.'        (nothing found)
     * Acknowledgement page: 'Your PDF has been generated successfully! Click here to download PDF'
       (the link is session-bound and serves the portal's own PDF)
Skipped when Chromium is not installed."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from app.services import tnreginet as T
from app.services.browser import browser_session

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

PAGE = """<html><head><meta charset="utf-8"></head><body><h1>Search Encumbrance Certificate</h1>
<input id="btn_SearchDoc" type="button" value="Search"><div id="msg"></div>
<script>
const MODE = new URLSearchParams(location.search).get('mode');
document.getElementById('btn_SearchDoc').onclick = () => setTimeout(() => {
  if (MODE === 'captcha') { document.getElementById('msg').innerText = 'Please Enter Valid Captcha'; return; }
  if (MODE === 'toomany') {
    const w = document.createElement('div'); w.className = 'smoke-base smoke-visible smoke-alert';
    w.innerHTML = '<div class="dialog smoke"><div class="dialog-inner">Number of Schedules for provided search criteria is more than 200.Please provide the email address and EC pdf will be sent on the same.<div class="dialog-buttons"><button>Ok</button></div></div></div>';
    document.body.appendChild(w); return;
  }
  const SAYS = {nodata: 'No digitized data is available for this selected vilage.: OTTIYAMBAKKAM', limit: 'Maximum Limit of 100 request for 1 day has been exceeded',
    network: 'Http error 0: OK', toomanytamil: 'வழங்கப்பட்ட தேடுதல் காலத்திற்கான பதிவுகளின் எண்ணிக்கை, அதிகபட்ச எண்ணிக்கையை அடைந்தது. தயவுசெய்து தேடுதல் காலத்தைக் குறைக்கவும்.'};
  if (SAYS[MODE]) {
    const w = document.createElement('div'); w.className = 'smoke-base smoke-visible smoke-alert';
    w.innerHTML = '<div class="dialog smoke"><div class="dialog-inner">' + SAYS[MODE] + '<div class="dialog-buttons"><button>Ok</button></div></div></div>';
    document.body.appendChild(w); return;
  }
  const d = document.createElement('div'); d.className = 'smoke-base smoke-visible smoke-alert';
  d.innerHTML = '<div class="dialog smoke"><div class="dialog-inner">Data Availability Period for Village Karanai<br> Thiruporur Sub Registrar Office: From 02-Jan-2011 To 30-Jul-2025 <br>'
    + '<div class="dialog-buttons"><button id="alert-ok-1">Ok</button></div></div></div>';
  document.body.appendChild(d);
  d.querySelector('button').onclick = () => { d.remove();
    setTimeout(() => {
      if (MODE === 'empty') { document.getElementById('msg').innerText = 'No Documents registered during the Search Period.'; return; }
      document.body.innerHTML = '<h2>Acknowledgement</h2><p>Your PDF has been generated successfully!</p>'
        + '<a href="/portal/webHP?requestType=ApplicationRH&actionVal=dwnLoadPdf&screenId=700786&attachId=1120373484&digiSignPosition=bottom right&isECValid=N" target="_blank"><span>Click here</span></a> to download PDF'
        + '<input type="button" id="okBtn" value="OK">';
    }, 400); };
}, 250);
</script></body></html>"""


class Portal(BaseHTTPRequestHandler):
    bad_pdf = False

    def log_message(self, *a):  # silence
        pass

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        if u.path == "/form":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Set-Cookie", "JSESSIONID=abc123; Path=/")
            self.end_headers()
            self.wfile.write(PAGE.encode())
        elif u.path == "/portal/webHP" and "dwnLoadPdf" in parse_qs(u.query).get("actionVal", [""])[0]:
            if "JSESSIONID=abc123" not in (self.headers.get("Cookie") or ""):  # the link is bound to the browser session
                self.send_response(403)
                self.end_headers()
                return
            body = b"<html>error page</html>" if Portal.bad_pdf else PDF
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if Portal.bad_pdf else "application/pdf")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Portal)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module", autouse=True)
def need_chromium():
    try:
        with browser_session(headless=True):
            pass
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Chromium not available: {str(e)[:60]}")


def submit(server, mode):
    Portal.bad_pdf = False
    cm = browser_session(headless=True)
    _b, ctx, page = cm.__enter__()
    page.goto(f"{server}/form?mode={mode}")
    page.click("#btn_SearchDoc")
    seen: list[str] = []
    msgs: list[str] = []
    outcome, pg = T._wait_outcome(page, ctx, 10, lambda: False, [], msgs.append, seen)
    return cm, ctx, outcome, pg, seen, msgs


def test_ok_is_pressed_at_once_and_the_pdf_is_downloaded_through_the_same_session(server, tmp_path):
    cm, ctx, outcome, pg, seen, msgs = submit(server, "ok")
    try:
        assert outcome == "pdf"
        assert any("Data Availability Period for Village Karanai" in m for m in seen)  # the dialog was confirmed
        assert any(m.startswith("Portal: Data Availability Period") for m in msgs)
        path = T._download_pdf(ctx, pg, tmp_path / "ec.pdf")
        assert path.read_bytes() == PDF  # fetched with the browser's own cookie (a bare request would get 403)
    finally:
        cm.__exit__(None, None, None)


def test_a_link_that_does_not_return_a_pdf_is_an_error_not_a_saved_file(server, tmp_path):
    cm, ctx, outcome, pg, *_ = submit(server, "ok")
    try:
        Portal.bad_pdf = True
        with pytest.raises(T.PortalError):
            T._download_pdf(ctx, pg, tmp_path / "bad.pdf")
        assert not (tmp_path / "bad.pdf").exists()
    finally:
        Portal.bad_pdf = False
        cm.__exit__(None, None, None)


def test_no_documents_is_an_empty_result_not_a_timeout(server):
    cm, _ctx, outcome, _pg, seen, _msgs = submit(server, "empty")
    try:
        assert outcome == "empty" and any("Data Availability" in s for s in seen)
    finally:
        cm.__exit__(None, None, None)


def test_wrong_captcha_is_recognised(server):
    cm, _ctx, outcome, *_ = submit(server, "captcha")
    try:
        assert outcome == "captcha_invalid"
    finally:
        cm.__exit__(None, None, None)


def test_more_than_200_entries_is_recognised_at_once_instead_of_waiting_for_the_timeout(server):
    import time

    t0 = time.time()
    cm, _ctx, outcome, _pg, _seen, _msgs = submit(server, "toomany")
    try:
        assert outcome == "too_many" and time.time() - t0 < 9
    finally:
        cm.__exit__(None, None, None)


@pytest.mark.parametrize("mode,expected", [("nodata", "no_data"), ("limit", "limit"), ("network", "network"), ("toomanytamil", "too_many")])
def test_what_the_portal_says_is_understood_at_once(server, mode, expected):
    cm, _ctx, outcome, *_ = submit(server, mode)
    try:
        assert outcome == expected
    finally:
        cm.__exit__(None, None, None)
