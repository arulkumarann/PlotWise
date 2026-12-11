"""Record TNGIS GI Viewer network calls while YOU use it (sign in + click a parcel).

Run:  python -m app.tools.tngis_probe
It opens a visible browser. Sign in yourself, open the viewer, find a village and click a survey
parcel. Close the browser when done. Only request method/URL/status and a trimmed request body are
saved to data/tngis_probe.json: cookies, Authorization headers and anything that looks like a
password are never written.
"""
from __future__ import annotations

import json
import re
import sys
import time

from ..config import env
from ..services.browser import browser_session

SECRET = re.compile(r"(pass(word)?|pwd|token|secret|otp|captcha)=[^&\s]+", re.I)


def main() -> int:
    out = env().data_dir / "tngis_probe.json"
    calls: list[dict] = []
    print("Opening TNGIS in a visible browser. Sign in, open the GI Viewer and click a survey parcel.")
    print("Close the browser window when you are done.")
    with browser_session(headless=False, viewport=(1400, 900)) as (_b, ctx, page):
        def on_req(req):
            if req.resource_type in ("xhr", "fetch") and "tngis" in req.url:
                body = SECRET.sub(r"\1=<redacted>", (req.post_data or "")[:600])
                calls.append({"t": round(time.time(), 1), "method": req.method, "url": SECRET.sub(r"\1=<redacted>", req.url), "body": body})

        ctx.on("request", on_req)
        page.goto("https://tngis.tn.gov.in/apps/gi_viewer/", wait_until="domcontentloaded")
        try:
            while ctx.pages:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    out.write_text(json.dumps(calls, indent=1), encoding="utf-8")
    print(f"Saved {len(calls)} calls to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
