import httpx
import pytest
from conftest import run

import vendors.base as vbase
import vendors.goodsmile as g
from vendors import VendorError

# Shaped like real goodsmile.com product pages (text, meta tags and a decoy price in a script).
OPEN_PAGE = """<html><head>
<meta property="og:title" content="Nendoroid Sora Kasugano｜Good Smile Company">
<meta property="og:image" content="https://www.goodsmile.com/gsc-webrevo-sdk-storage-prd/product/image/56066/abc.jpg">
<title>Nendoroid Sora Kasugano｜Good Smile Company</title>
<script>var decoy = '¥999,999';</script><style>.x{}</style></head><body>
<a href="#bonusContainer">View bonus information</a>
<p>￥6,800</p>
<p>Preorders Open Now Preorder Period: 2026/08/25〜2026/10/07 (JST)</p>
<p>Shipping 02/2027・Limit 3 per person</p><h2>Variant</h2>
<p>(Rerelease) Nendoroid Sora Kasugano - Release Date: 02/2027</p>
<p>Nendoroid Sora Kasugano - Release Date: 07/2024</p>
</body></html>"""

OLD_PAGE = """<html><head><title>Nendoroid Astro｜Good Smile Company</title></head><body>
<h1>Nendoroid Astro</h1><p>¥7,000</p><p>Preorders Closed</p>
<p>Nendoroid Astro - Release Date: 12/2022</p></body></html>"""

NO_PRICE_PAGE = "<html><head><title>Loading｜Good Smile Company</title></head><body>Please enable JavaScript</body></html>"


def test_parses_an_open_preorder():
    page = g.parse_html(OPEN_PAGE)
    assert page.title == "Nendoroid Sora Kasugano"
    assert page.price_jpy == 6800  # not the decoy inside <script>
    assert (page.release_label, page.release_date) == ("Feb-2027", "2027-02-01")
    assert (page.preorder_start, page.preorder_end) == ("2026-08-25", "2026-10-07")
    assert page.image_url.endswith("/56066/abc.jpg")


def test_falls_back_to_release_date_line_and_half_width_yen():
    page = g.parse_html(OLD_PAGE)
    assert page.title == "Nendoroid Astro"
    assert page.price_jpy == 7000
    assert page.release_date == "2022-12-01"
    assert page.preorder_start is None


def test_page_without_price():
    page = g.parse_html(NO_PRICE_PAGE)
    assert page.price_jpy is None and page.title == "Loading"
    assert g.parse_html("").title is None


def test_bad_month_is_ignored():
    assert g.parse_html("<p>¥100</p><p>Shipping 13/2027</p>").release_date is None


@pytest.mark.parametrize(
    "url,pid",
    [
        ("https://www.goodsmile.com/en/product/56066/Nendoroid+Sora+Kasugano", "56066"),
        ("https://www.goodsmile.com/ja/product/56066/x?utm=1", "56066"),
        ("https://goodsmile.com/en/product/60266", "60266"),
        ("https://www.goodsmile.com/en/product/0123/", "123"),
    ],
)
def test_product_ids(url, pid):
    assert g.extract_product_id(url) == pid
    assert g.key_for(pid) == f"GSC-{pid}"
    assert g.matches(url)


@pytest.mark.parametrize("url", ["https://www.goodsmile.com/en/news/7024", "https://www.goodsmile.com/en", "https://www.goodsmile.com/en/product/abc"])
def test_non_product_links_are_rejected(url):
    with pytest.raises(VendorError) as err:
        g.extract_product_id(url)
    assert err.value.code == "invalid_url"


def test_does_not_claim_other_sites():
    assert not g.matches("https://www.amiami.com/eng/detail/?gcode=FIGURE-1")
    assert not g.matches("https://evilgoodsmile.com/en/product/1")
    assert not g.matches("")


def test_payment_estimate_is_three_weeks_before_shipping_month():
    from datetime import date

    assert g.estimate_payment_date("2027-02-01", today=date(2026, 12, 13)) == "2027-01-11"
    assert g.estimate_payment_date("2026-12-01", today=date(2026, 12, 13)) is None  # already past
    assert g.estimate_payment_date(None) is None
    assert g.estimate_payment_date("nonsense") is None


def _transport(pages: dict, image: bytes = b"\x89PNGfake", log: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if log is not None:
            log.append(str(request.url))
        if request.url.path.startswith("/en/product/"):
            status, body = pages.get(request.url.path.rsplit("/", 1)[-1], (404, ""))
            return httpx.Response(status, text=body)
        if request.url.path.endswith(".jpg"):
            return httpx.Response(200, content=image, headers={"content-type": "image/jpeg"})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_fetch_reads_the_page_over_http_and_saves_the_image():
    from config import IMAGES_DIR

    log: list = []
    vbase.HTTP_TRANSPORT = _transport({"56066": (200, OPEN_PAGE)}, log=log)
    result = run(g.fetch("https://www.goodsmile.com/en/product/56066/Nendoroid+Sora+Kasugano"))
    assert (result.vendor, result.key, result.name) == ("goodsmile", "GSC-56066", "Nendoroid Sora Kasugano")
    assert result.price_jpy == 6800 and result.release_date == "2027-02-01"
    assert result.url == "https://www.goodsmile.com/en/product/56066"
    assert result.image_filename == "GSC-56066.jpg"
    assert (IMAGES_DIR / "GSC-56066.jpg").read_bytes() == b"\x89PNGfake"
    assert result.warnings == []
    assert not any("playwright" in entry for entry in log)


def test_fetch_missing_product_is_a_clear_error():
    vbase.HTTP_TRANSPORT = _transport({})
    with pytest.raises(VendorError) as err:
        run(g.fetch("https://www.goodsmile.com/en/product/999"))
    assert err.value.code == "not_found"


def test_fetch_uses_the_browser_when_http_has_no_price(monkeypatch):
    vbase.HTTP_TRANSPORT = _transport({"56066": (200, NO_PRICE_PAGE)})
    used = []

    async def fake_browser(url, headless):
        used.append(url)
        return OPEN_PAGE

    monkeypatch.setattr(g, "_browser_html", fake_browser)
    result = run(g.fetch("https://www.goodsmile.com/en/product/56066"))
    assert used and result.price_jpy == 6800


def test_fetch_uses_the_browser_when_http_is_blocked(monkeypatch):
    vbase.HTTP_TRANSPORT = _transport({"56066": (403, "blocked")})

    async def fake_browser(url, headless):
        return OPEN_PAGE

    monkeypatch.setattr(g, "_browser_html", fake_browser)
    assert run(g.fetch("https://www.goodsmile.com/en/product/56066")).price_jpy == 6800


def test_fetch_reports_security_check(monkeypatch):
    vbase.HTTP_TRANSPORT = _transport({"1": (403, "x")})

    async def fake_browser(url, headless):
        return "<html><title>Just a moment...</title><body>Checking your browser</body></html>"

    monkeypatch.setattr(g, "_browser_html", fake_browser)
    with pytest.raises(VendorError) as err:
        run(g.fetch("https://www.goodsmile.com/en/product/1"))
    assert err.value.code == "security_check"


def test_fetch_warns_instead_of_guessing(monkeypatch):
    page = "<html><head><title>Nendoroid Thing｜Good Smile Company</title></head><body>Coming soon</body></html>"
    vbase.HTTP_TRANSPORT = _transport({"7": (200, page)})

    async def fake_browser(url, headless):
        return page

    monkeypatch.setattr(g, "_browser_html", fake_browser)
    result = run(g.fetch("https://www.goodsmile.com/en/product/7"))
    assert result.price_jpy is None
    assert "price_not_found" in result.warnings and "release_not_found" in result.warnings
