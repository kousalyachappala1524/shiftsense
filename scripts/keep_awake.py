"""Open the public demo in a real browser, wake it if Streamlit Community Cloud put it to sleep, and warm
all four region x industry views.

Community Cloud sleeps an app after a period with no visitors, and the next visitor (often a
recruiter clicking a link) lands on a "This app has gone to sleep" page instead of the app.
A woken or restarted app also starts with empty caches, so the first visitor to each view waits for
the data, forecast and rota to load. .github/workflows/keep-awake.yml runs this every few hours: it
wakes the app, then opens India/UK x Retail/GCC once each so every later visitor gets a warm page.

Usage: python scripts/keep_awake.py [app_url]
"""

from __future__ import annotations

import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

APP_URL = sys.argv[1] if len(sys.argv) > 1 else "https://shiftsense-demo.streamlit.app/"
WAKE_BUTTON = "Yes, get this app back up!"
READY_TEXT = "ShiftSense"
# The impact banner is drawn once the rota is loaded. It is upper-cased by CSS, so match case-insensitively.
LOADED = re.compile(r"optimisation impact", re.I)
VIEWS = ("?mode=india&industry=retail", "?mode=uk&industry=retail", "?mode=india&industry=gcc",
         "?mode=uk&industry=gcc")
TIMEOUT_S = 300
VIEW_TIMEOUT_S = 120


def _wait_for(page, locate, timeout_s: float) -> bool:
    """True once locate(frame) finds something in any frame (Community Cloud runs the app in an iframe)."""
    start = time.time()
    while time.time() - start < timeout_s:
        for frame in page.frames:
            try:
                if locate(frame).count():
                    return True
            except Exception:  # noqa: BLE001 - frames can detach while the app restarts
                pass
        time.sleep(2)
    return False


def main() -> int:
    base = APP_URL.split("?")[0]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("PW_CHANNEL") or None)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(base, wait_until="domcontentloaded", timeout=120_000)
        time.sleep(8)

        button = page.get_by_role("button", name=WAKE_BUTTON)
        if button.count():
            print("App was asleep: clicking the wake button")
            button.click()
        else:
            print("App was awake")

        start = time.time()
        if not _wait_for(page, lambda f: f.get_by_role("heading", name=READY_TEXT), TIMEOUT_S):
            page.screenshot(path="keep_awake_failure.png", full_page=True)
            print("App did not come up in time", file=sys.stderr)
            browser.close()
            return 1
        print(f"App is up ({time.time() - start:.0f}s)")

        failed = []
        for view in VIEWS:
            t0 = time.time()
            page.goto(base + view, wait_until="domcontentloaded", timeout=120_000)
            if _wait_for(page, lambda f: f.get_by_text(LOADED), VIEW_TIMEOUT_S):
                print(f"Warmed {view} ({time.time() - t0:.0f}s)")
            else:
                failed.append(view)
                print(f"{view} did not finish loading", file=sys.stderr)
        time.sleep(20)  # stay connected briefly so the visit counts as activity
        if failed:
            page.screenshot(path="keep_awake_failure.png", full_page=True)
        browser.close()
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
