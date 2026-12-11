"""Playwright (sync API) helpers. Always called from worker threads, never from the event loop."""
from __future__ import annotations

import asyncio
import contextlib
import sys
from typing import Iterator

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright


@contextlib.contextmanager
def browser_session(headless: bool = True, viewport: tuple[int, int] = (1400, 1200)) -> Iterator[tuple[Browser, BrowserContext, Page]]:
    if sys.platform == "win32":
        # uvicorn may have switched the policy to Selector; Playwright needs subprocess support (Proactor).
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, locale="en-IN")
        page = context.new_page()
        try:
            yield browser, context, page
        finally:
            with contextlib.suppress(Exception):
                context.close()
            with contextlib.suppress(Exception):
                browser.close()
