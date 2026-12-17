"""Runs the browser-driven parts of the shop adapters against local fake product pages.

These use a real (headless) Chromium, so they are marked e2e. Set E2E_BROWSER_PATH to use a
specific Chromium executable; otherwise Playwright's own Chromium is used.
"""

from __future__ import annotations

import http.server
import os
import threading

import pytest
from conftest import run

import vendors.amiami as amiami
import vendors.base as vbase
import vendors.goodsmile as goodsmile
from vendors import VendorError

pytestmark = pytest.mark.e2e
pytest.importorskip("playwright.sync_api")

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

AMIAMI_PAGE = """<html><head><title>AmiAmi [Character & Hobby Shop]</title></head><body>
<div class="product_detail"><h2>Demo Figure: Test Idol 1/7 Scale Figure (Pre-order)</h2>
<div class="img_box"><img src="http://127.0.0.1:{port}/photo.png"></div>
<p>Price 12,800 JPY</p><p>Release Date: Dec-2026</p></div>
<div class="related"><p>Other item 999 JPY</p></div></body></html>"""

GSC_PAGE = """<html><head><meta property="og:title" content="Nendoroid Demo｜Good Smile Company"></head>
<body><div id="app"></div><script>
setTimeout(() => { document.getElementById('app').innerHTML =
  '<p>￥6,800</p><p>Shipping 02/2027・Limit 3 per person</p>'; }, 300);
</script></body></html>"""

CHALLENGE = "<html><head><title>Just a moment...</title></head><body>Checking your browser before accessing</body></html>"


@pytest.fixture(scope="module")
def site():
    pages: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/photo.png":
                body, kind = PNG, "image/png"
            elif self.path in pages:
                body, kind = pages[self.path].replace("{port}", str(self.server.server_address[1])).encode(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    pages["/amiami"], pages["/gsc"], pages["/challenge"] = AMIAMI_PAGE, GSC_PAGE, CHALLENGE
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(autouse=True)
def browser_settings(monkeypatch):
    exe = os.environ.get("E2E_BROWSER_PATH", "")
    monkeypatch.setattr(vbase, "BROWSER_PATH", exe)
    monkeypatch.setattr(vbase, "BROWSER", "")


def test_amiami_page_is_read_by_a_real_browser(site):
    result = run(amiami.scrape_page(f"{site}/amiami", "FIGURE-123456", headless=True))
    assert result["price"] == 12800  # the product's price, not the "related items" one
    assert result["title"] == "Demo Figure: Test Idol 1/7 Scale Figure (Pre-order)"
    assert (result["release_label"], result["release_date"]) == ("Dec-2026", "2026-12-01")
    assert result["image_url"].endswith("/photo.png")


def test_amiami_security_check_is_reported_not_saved_as_an_item(site):
    with pytest.raises(VendorError) as err:
        run(amiami.scrape_page(f"{site}/challenge", "FIGURE-123456", headless=True))
    assert err.value.code == "security_check"


def test_good_smile_page_that_needs_javascript_is_read_through_the_browser(site):
    html = run(goodsmile._browser_html(f"{site}/gsc", headless=True))
    page = goodsmile.parse_html(html)
    assert page.title == "Nendoroid Demo" and page.price_jpy == 6800 and page.release_date == "2027-02-01"


def test_a_missing_browser_gives_a_clear_error(monkeypatch, site):
    monkeypatch.setattr(vbase, "BROWSER_PATH", "")
    monkeypatch.setattr(vbase, "BROWSER", "msedge")  # not installed on the test machine
    with pytest.raises(VendorError) as err:
        run(goodsmile._browser_html(f"{site}/gsc", headless=True))
    assert err.value.code == "browser_unavailable"


def test_the_saved_browser_profile_is_created_per_browser(site):
    from config import PROFILE_DIR

    run(goodsmile._browser_html(f"{site}/gsc", headless=True))
    assert any(PROFILE_DIR.iterdir())


def test_image_download_saves_a_real_file(site):
    from config import IMAGES_DIR

    name = run(vbase.download_image(f"{site}/photo.png", "FIGURE-123456", "https://www.amiami.com/"))
    assert name == "FIGURE-123456.png" and (IMAGES_DIR / name).read_bytes() == PNG
    assert run(vbase.download_image(f"{site}/missing.png", "FIGURE-1234567", "x")) is None
    assert run(vbase.download_image(None, "FIGURE-1", "x")) is None


def test_check_browser_command_works_with_a_real_browser(capsys):
    import launcher

    assert launcher.check_browser() == 0
    assert "Browser OK" in capsys.readouterr().out


def test_check_browser_command_explains_a_missing_browser(monkeypatch, capsys):
    import launcher

    monkeypatch.setattr(vbase, "BROWSER_PATH", "")
    monkeypatch.setattr(vbase, "BROWSER", "msedge")
    assert launcher.check_browser() == 1
    assert "Install Microsoft Edge or Google Chrome" in capsys.readouterr().out
