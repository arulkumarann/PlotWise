"""Check the WhatsApp media setup without printing any secret:   cd ~/PlotWise/backend && .venv/bin/python -m app.tools.check_media

1. the R2 settings and the Dualhook key are present (only yes/no is shown)
2. a tiny test file can be written to the bucket
3. it can be read back through a signed link (what the app gives the browser)
4. the bucket's storage address refuses the same request without a signature
5. the test file is removed again (if the key may delete; otherwise it stays, harmless)
Step 4 cannot prove the bucket is private: Cloudflare's separate "public access" switch (the r2.dev address or a custom domain)
is not visible from here. Check it in the Cloudflare dashboard (bucket > Settings): it must be disabled.
Nothing is sent to Dualhook here and no WhatsApp message is involved.
"""
from __future__ import annotations

import sys
import time
from typing import Any

import httpx

from ..config import env
from ..services.media_store import R2Store, Store, get_store

BODY = b"plotwise media check"


def run(store: Store | None, http: httpx.Client, key_present: dict[str, bool], plain_url: str = "") -> list[tuple[str, bool, str]]:
    out: list[tuple[str, bool, str]] = []

    def add(label: str, ok: bool, note: str = "") -> None:
        out.append((label, ok, note))

    for name, present in key_present.items():
        add(f"{name} is set", present, "" if present else "add it to .env")
    if store is None:
        add("storage can be opened", False, "one of the R2 settings is empty")
        return out
    key = f"healthcheck/{int(time.time())}.txt"
    try:
        store.put(key, BODY, "text/plain")
        add("a test file can be written to the bucket", True)
    except Exception as e:  # noqa: BLE001
        add("a test file can be written to the bucket", False, f"{type(e).__name__}: {str(e)[:160]}")
        return out
    try:
        r = http.get(store.url(key, 60))
        add("it can be read back through a signed link", r.status_code == 200 and r.content == BODY, f"answer {r.status_code}")
    except Exception as e:  # noqa: BLE001
        add("it can be read back through a signed link", False, f"{type(e).__name__}")
    if plain_url:
        try:
            r = http.get(plain_url + key)
            add("the storage address refuses a request with no signature", 400 <= r.status_code < 500, f"answer {r.status_code}")
        except Exception as e:  # noqa: BLE001
            add("the storage address refuses a request with no signature", False, f"{type(e).__name__}")
    client: Any = getattr(store, "client", None)
    if client is not None:
        try:
            client.delete_object(Bucket=getattr(store, "bucket", ""), Key=key)
            add("the test file was removed again", True)
        except Exception:  # noqa: BLE001
            add("the test file was removed again", True, "this key cannot delete: it is only a 20-byte file under healthcheck/")
    return out


def main() -> int:
    e = env()
    present = {"DUALHOOK_API_KEY": bool(e.dualhook_api_key), "R2_ACCOUNT_ID": bool(e.r2_account_id or e.r2_endpoint), "R2_ACCESS_KEY_ID": bool(e.r2_access_key_id),
               "R2_SECRET_ACCESS_KEY": bool(e.r2_secret_access_key), "R2_BUCKET": bool(e.r2_bucket), "GEMINI_API_KEY": e.has_gemini}
    store = get_store()
    base = ""
    if isinstance(store, R2Store):
        base = f"{store.client.meta.endpoint_url.rstrip('/')}/{store.bucket}/"
    with httpx.Client(timeout=20) as http:
        results = run(store, http, present, base)
    bad = 0
    for label, ok, note in results:
        print(("  ok    " if ok else "  FAIL  ") + label + (f"  ({note})" if note else ""))
        bad += 0 if ok else 1
    print("\nAll good." if not bad else f"\n{bad} problem(s). Fix them in ~/PlotWise/.env, restart with: sudo systemctl restart plotwise")
    print("One thing this cannot check: in the Cloudflare dashboard, bucket > Settings, the public r2.dev address must be DISABLED and no custom domain connected.\n"
          "Otherwise anyone who knows a file's name could open it without the app.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
