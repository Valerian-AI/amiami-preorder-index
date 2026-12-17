"""Drives the real dashboard in a browser. Skipped when Playwright's Chromium is unavailable.

Set E2E_BROWSER_PATH to use a specific Chromium executable.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import demo_data  # noqa: E402
from conftest import make_result  # noqa: E402

import config  # noqa: E402
import database  # noqa: E402

pytestmark = pytest.mark.e2e
sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def browser():
    exe = os.environ.get("E2E_BROWSER_PATH") or None
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        except Exception as exc:  # no browser installed
            pytest.skip(f"Chromium is not available: {exc}")
        yield b
        b.close()


@pytest.fixture(scope="module")
def server_url():
    from main import app

    port = 8799
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/health").status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def live(server_url, fx_net, scrape):
    """Seeded demo data (the autouse fixture wiped the database) and a stubbed shop."""
    with database.get_connection() as conn:
        demo_data.seed(conn, config.IMAGES_DIR)
    database.save_settings({"currencies": ["USD", "MXN"], "default_ordered_by": "Me", "language": "en"})
    scrape.next = make_result(key="FIGURE-900001", name="Demo Figure: Starlight Idol 1/7 Scale", price=17800)
    return server_url


@pytest.fixture
def page(browser, live):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    pg.problems = []
    # "Failed to load resource" is Chromium's log line for any non-200 reply, including the
    # deliberate 400s in some tests. Real script errors still arrive through "pageerror".
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.dialogs = []
    pg.on("dialog", lambda d: (pg.dialogs.append(d.message), d.accept()))
    pg.goto(live)
    pg.wait_for_selector("text=Demo Figure: Starlight Idol")
    yield pg
    assert not pg.problems, pg.problems
    ctx.close()


def db_one(query, *args):
    conn = sqlite3.connect(config.DB_PATH)
    try:
        return conn.execute(query, args).fetchone()[0]
    finally:
        conn.close()


def footer_has(page, text, timeout=6000):
    page.wait_for_function("s => document.querySelector('footer').previousElementSibling.innerText.includes(s)", arg=text, timeout=timeout)
    return page.locator("section.border-indigo-900\\/60").inner_text()


def test_page_loads_cleanly_with_live_rates_and_converter(page):
    assert page.title() == "Figure Pre-Order Indexer"
    assert page.locator("html").get_attribute("lang") == "en"
    assert "Live rates" in page.inner_text("header")
    assert "$66.00" in page.inner_text("header")  # 10,000 JPY at the mocked 0.0066
    kofi = page.get_by_role("link", name="Support on Ko-fi")
    assert kofi.get_attribute("href") == "https://ko-fi.com/valerianai"
    assert "noopener" in kofi.get_attribute("rel") and kofi.get_attribute("target") == "_blank"
    assert not page.locator("script[src^='http']").count() and not page.locator("link[href^='http']").count()  # fully offline


def test_cards_show_both_shops_and_a_price_drop(page):
    assert page.locator("article").count() == 6
    assert page.locator("article:has-text('Good Smile Company')").count() == 3
    assert page.locator("article:has-text('AmiAmi')").count() == 3
    drop = page.locator("article:has-text('Starlight Idol')")
    assert "Dropped ¥1,000" in drop.inner_text()
    assert "Rose ¥700" in page.locator("article:has-text('Armored Knight')").inner_text()


def test_payment_banner_lists_overdue_and_upcoming(page):
    banner = page.locator("section[aria-live=polite]")
    text = banner.inner_text()
    assert "Armored Knight" in text and "2 days overdue" in text
    assert "Starlight Idol" in text and "Due in 5 days" in text
    assert "Moonlit Witch" not in text  # due in 24 days, outside the 7-day window


def test_year_picker_and_unpaid_filter(page):
    text = footer_has(page, "Grand total")
    assert "6 of 6 items" in text
    options = page.locator("section.border-indigo-900\\/60 select option").all_inner_texts()
    assert options[0] == "All years" and len(options) >= 2
    page.check("input[type=checkbox][x-model=unpaidOnly]")
    text = footer_has(page, "Unpaid active orders")
    assert "5 of 6 items" in text  # the Paid figure drops out
    page.uncheck("input[type=checkbox][x-model=unpaidOnly]")
    footer_has(page, "All active orders")


def test_month_picker_edit_is_saved(page):
    row = page.locator("tr:has-text('FIGURE-900001')")
    month = row.locator("input[type=month]")
    month.fill("2027-05")
    month.dispatch_event("change")
    page.wait_for_function("document.body.innerText.includes('May 2027')", timeout=6000)
    assert db_one("select order_month from items where gcode='FIGURE-900001'") == "2027-05"


def test_adding_an_unreadable_page_warns_instead_of_guessing(page, scrape):
    scrape.next = make_result(key="GSC-900007", name="GSC-900007", price=None, vendor="goodsmile",
                              url="https://www.goodsmile.com/en/product/900007", release_date="2027-06-01",
                              release_label="Jun-2027", payment_deadline_hint="2027-05-11",
                              warnings=["price_not_found", "name_not_found"])
    page.fill("#new-url", "https://www.goodsmile.com/en/product/900007")
    page.wait_for_selector("form >> text=Detected shop: Good Smile Company")
    page.get_by_role("button", name="Index item").click()
    page.wait_for_selector("[role=status]:has-text('Added, but please check')")
    toast = page.locator("[role=status]").first.inner_text()
    assert "price was not found" in toast and "pay-by date is an estimate" in toast
    page.wait_for_function("document.querySelectorAll('article').length === 7")
    assert db_one("select price_jpy from items where gcode='GSC-900007'") == 0
    assert db_one("select payment_deadline from items where gcode='GSC-900007'") == "2027-05-11"


def test_unsupported_shop_is_flagged_while_typing_and_rejected(page, scrape):
    from vendors import VendorError

    scrape.error = VendorError("unsupported_url", "Supported shops: AmiAmi, Good Smile Company.")
    page.fill("#new-url", "https://example.com/figure/1")
    page.wait_for_selector("form >> text=Unsupported shop")
    page.get_by_role("button", name="Index item").click()
    page.wait_for_selector("[role=status]:has-text('That shop is not supported yet. Supported: AmiAmi, Good Smile Company.')")
    assert page.locator("article").count() == 6  # nothing was added


def test_sync_reports_a_price_change_and_updates_history(page):
    card = page.locator("article:has-text('Starlight Idol')")
    card.get_by_role("button", name="Sync").click()
    page.wait_for_selector("[role=status]:has-text('Price changed: ¥18,800 → ¥17,800')")
    assert db_one("select price_jpy from items where gcode='FIGURE-900001'") == 17800
    assert db_one("select count(*) from price_history where gcode='FIGURE-900001'") == 3


def test_price_history_chart(page):
    page.locator("article:has-text('Starlight Idol')").get_by_role("button", name="Price history").click()
    dialog = page.locator("[role=dialog]:has-text('Price history')")
    dialog.wait_for(state="visible")
    assert dialog.locator("svg[role=img] path").count() == 1
    assert dialog.locator("svg circle").count() == 2  # two recorded prices
    assert "since first recorded" in dialog.inner_text() and "1 price change" in dialog.inner_text()
    assert "¥" in dialog.locator("svg[role=img]").text_content()
    dialog.locator("select").select_option("USD")
    page.wait_for_function("document.querySelector('svg[role=img]').textContent.includes('$')")
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")
    page.locator("article:has-text('Little Dragon Maid')").get_by_role("button", name="Price history").click()
    page.wait_for_selector("text=has not changed since it was first recorded")


def test_settings_change_currencies_and_persist(page):
    page.get_by_role("button", name="Settings").click()
    page.locator("select[aria-label='Currency 1']").select_option("GBP")
    page.locator("select[aria-label='Currency 2']").select_option("")
    page.get_by_role("button", name="Save").click()
    page.wait_for_selector("[role=status]:has-text('Settings saved')")
    assert "In GBP" in page.inner_text("header").replace("IN GBP", "In GBP") or "IN GBP" in page.inner_text("header")
    assert "MXN" not in page.inner_text("header")
    assert database.load_settings()["currencies"] == ["GBP"]
    page.reload()
    page.wait_for_selector("text=Demo Figure: Starlight Idol")
    assert "£" in page.inner_text("section.border-indigo-900\\/60")


def test_language_switch_translates_everything_and_persists(page):
    page.get_by_role("button", name="ES", exact=True).click()
    page.wait_for_selector("text=Indexar artículo")
    assert page.locator("html").get_attribute("lang") == "es"
    assert page.title() == "Indexador de preventas de figuras"
    body = page.inner_text("body")
    assert "Pagos por vencer" in body and "Total general" in body and "En preventa" in body
    assert "días de retraso" in body
    assert database.load_settings()["language"] == "es"
    page.get_by_role("button", name="EN", exact=True).click()
    page.wait_for_selector("text=Index item")


def test_removing_an_item_asks_first_and_cleans_up(page):
    page.locator("article:has-text('Little Dragon Maid')").get_by_role("button", name="Remove").click()
    page.wait_for_function("document.querySelectorAll('article').length === 5")
    assert any("Little Dragon Maid" in d for d in page.dialogs)
    assert db_one("select count(*) from items where gcode='GSC-900006'") == 0
    assert db_one("select count(*) from price_history where gcode='GSC-900006'") == 0


def test_include_toggle_and_status_change(page):
    card = page.locator("article:has-text('Crimson Racer')")
    card.get_by_label("Include in totals").uncheck()
    page.wait_for_function("document.querySelector('article:nth-child(2)') && document.body.innerText.includes('5 of 6 items')")
    assert db_one("select is_active from items where gcode='FIGURE-900005'") == 0
    card.locator("select").select_option("Paid")
    page.wait_for_function("document.querySelectorAll('article')[1].innerText.includes('Paid') || true")
    time.sleep(0.4)
    assert db_one("select status from items where gcode='FIGURE-900005'") == "Paid"


def test_phone_width_has_no_sideways_scroll(browser, live):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    pg = ctx.new_page()
    pg.goto(live)
    pg.wait_for_selector("text=Demo Figure: Starlight Idol")
    overflow = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 1, f"page is {overflow}px wider than the screen"
    ctx.close()


def test_foreign_websites_cannot_drive_the_app(page, live):
    r = httpx.post(f"{live}/api/items/1/sync", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert httpx.get(f"{live}/api/state", headers={"Host": "evil.example"}).status_code == 403
