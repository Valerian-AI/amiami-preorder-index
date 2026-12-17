"""Regenerate docs/screenshots/*.png from fake demo data.

    python tools/make_screenshots.py

Needs Playwright's Chromium (`playwright install chromium`). Set E2E_BROWSER_PATH to use a
different Chromium executable. Nothing from your real database is used.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["FPI_DATA_DIR"] = tempfile.mkdtemp(prefix="fpi-shots-")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import demo_data  # noqa: E402
import httpx  # noqa: E402
import uvicorn  # noqa: E402

import config  # noqa: E402
import database  # noqa: E402
import fx  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
PORT = 8765
DEMO_RATES = {"USD": 0.0066, "EUR": 0.0057, "GBP": 0.0049, "MXN": 0.12}
DEMO_NAMES = {"USD": "United States Dollar", "EUR": "Euro", "GBP": "British Pound", "MXN": "Mexican Peso"}


def start_server():
    from main import app

    fx.TRANSPORT = httpx.MockTransport(lambda req: httpx.Response(
        200, json={"base": "JPY", "rates": {s: DEMO_RATES[s] for s in req.url.params.get("symbols", "").split(",") if s in DEMO_RATES}}
        if req.url.path.endswith("/latest") else DEMO_NAMES))
    database.init_db()
    with database.get_connection() as conn:
        demo_data.seed(conn, config.IMAGES_DIR)
    database.save_settings({"currencies": ["USD", "MXN"], "default_ordered_by": "Me"})
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/api/health").status_code == 200:
                return server
        except httpx.HTTPError:
            time.sleep(0.2)
    raise SystemExit("server did not start")


def main() -> None:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    server = start_server()
    base = f"http://127.0.0.1:{PORT}"
    exe = os.environ.get("E2E_BROWSER_PATH") or None
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])

        def shot(page, name, **kw):
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / f"{name}.png"), **kw)
            print("wrote", name)

        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
        page.goto(base)
        page.wait_for_selector("text=Demo Figure: Starlight Idol")
        shot(page, "dashboard")
        page.locator("text=Monthly order totals").first.scroll_into_view_if_needed()
        page.evaluate("window.scrollTo(0, document.querySelector('section.panel.overflow-hidden').offsetTop - 20)")
        shot(page, "ledger")
        page.evaluate("window.scrollTo(0, 0)")
        page.locator("button[aria-label='Price history']").first.click()
        page.wait_for_selector("svg[role=img]")
        shot(page, "price-history")
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Settings").click()
        page.wait_for_selector("#settings-title")
        shot(page, "settings")
        page.keyboard.press("Escape")

        # Spanish
        httpx.put(f"{base}/api/settings", json={"language": "es"})
        page.reload()
        page.wait_for_selector("text=Demo Figure: Starlight Idol")
        shot(page, "dashboard-es")
        httpx.put(f"{base}/api/settings", json={"language": "en"})

        mobile = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="en-US")
        mobile.goto(base)
        mobile.wait_for_selector("text=Demo Figure: Starlight Idol")
        shot(mobile, "mobile")
        browser.close()
    server.should_exit = True
    shutil.rmtree(os.environ["FPI_DATA_DIR"], ignore_errors=True)


if __name__ == "__main__":
    main()
