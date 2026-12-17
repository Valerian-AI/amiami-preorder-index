"""Good Smile Company online store (goodsmile.com).

Product pages show the price, shipping month and preorder period as plain text, so the page
is read over HTTP first (fast, no browser window). If that gives no price, for example
because the page needs JavaScript, the same parser runs on a real browser's page instead.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

from .base import (
    BROWSER_LOCK,
    ScrapeResult,
    VendorError,
    clean_spaces,
    download_image,
    launch_context,
    make_client,
    month_label_and_date,
)

logger = logging.getLogger("fpi.goodsmile")

NAME = "goodsmile"
LABEL = "Good Smile Company"
EXAMPLE = "https://www.goodsmile.com/en/product/12345/Nendoroid-Example"

PRODUCT_RE = re.compile(r"/product/(\d{1,9})(?:[/?#]|$)")
YEN_RE = re.compile(r"[¥￥]\s*(\d[\d,]*)")
SHIPPING_RE = re.compile(r"Shipping\s+(\d{1,2})\s*/\s*(\d{4})")
RELEASE_RE = re.compile(r"Release\s*Date\s*:\s*(\d{1,2})\s*/\s*(\d{4})")
PERIOD_RE = re.compile(r"Preorder\s+Period\s*:\s*(\d{4}/\d{2}/\d{2})\s*[~〜～\-–]\s*(\d{4}/\d{2}/\d{2})")
SITE_SUFFIX_RE = re.compile(r"\s*[｜|]\s*Good Smile Company.*$", re.I)
CHALLENGE_MARKERS = ("just a moment", "verify you are human", "checking your browser")


@dataclass
class GscPage:
    title: str | None = None
    image_url: str | None = None
    price_jpy: int | None = None
    release_label: str | None = None
    release_date: str | None = None
    preorder_start: str | None = None
    preorder_end: str | None = None


def matches(url: str) -> bool:
    host = (urlparse((url or "").strip()).hostname or "").lower()
    return host == "goodsmile.com" or host.endswith(".goodsmile.com")


def extract_product_id(url: str) -> str:
    found = PRODUCT_RE.search(urlparse((url or "").strip()).path + "/")
    if not found:
        raise VendorError("invalid_url", "Could not find a product number in the Good Smile Company URL.")
    return str(int(found.group(1)))


def key_for(product_id: str) -> str:
    return f"GSC-{product_id}"


def normalized_url(product_id: str) -> str:
    return f"https://www.goodsmile.com/en/product/{product_id}"


def clean_title(raw: str | None) -> str | None:
    text = SITE_SUFFIX_RE.sub("", clean_spaces(raw)).strip()
    return text or None


def _month_from(match: re.Match | None) -> tuple[str | None, str | None]:
    if not match:
        return None, None
    month, year = int(match.group(1)), int(match.group(2))
    if not 1 <= month <= 12:
        return None, None
    return month_label_and_date(year, month)


def _iso(day: str) -> str:
    return day.replace("/", "-")


def parse_html(html: str, page_url: str = "https://www.goodsmile.com/") -> GscPage:
    soup = BeautifulSoup(html or "", "html.parser")
    page = GscPage()

    og_title = soup.find("meta", attrs={"property": "og:title"})
    raw_title = og_title.get("content") if og_title else None
    if not raw_title and soup.title and soup.title.string:
        raw_title = soup.title.string
    if not raw_title:
        h1 = soup.find("h1")
        raw_title = h1.get_text(" ") if h1 else None
    page.title = clean_title(raw_title)

    og_image = soup.find("meta", attrs={"property": "og:image"})
    if og_image and og_image.get("content"):
        page.image_url = urljoin(page_url, og_image["content"])

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text("\n")
    text = "\n".join(clean_spaces(line) for line in text.splitlines() if clean_spaces(line))

    yen = YEN_RE.search(text)
    if yen:
        value = int(yen.group(1).replace(",", ""))
        page.price_jpy = value if value > 0 else None

    # "Shipping 02/2027" belongs to the variant that is currently on sale; the older
    # "Release Date" lines are only a fallback.
    page.release_label, page.release_date = _month_from(SHIPPING_RE.search(text))
    if page.release_date is None:
        page.release_label, page.release_date = _month_from(RELEASE_RE.search(text))

    period = PERIOD_RE.search(text)
    if period:
        page.preorder_start, page.preorder_end = _iso(period.group(1)), _iso(period.group(2))
    return page


def estimate_payment_date(release_date: str | None, today: date | None = None) -> str | None:
    """Cards and PayPal are charged 2-3 weeks before shipping, so use 3 weeks before the
    start of the shipping month as an early, conservative estimate. Past dates are dropped."""
    if not release_date:
        return None
    try:
        estimate = date.fromisoformat(release_date) - timedelta(days=21)
    except ValueError:
        return None
    return estimate.isoformat() if estimate >= (today or date.today()) else None


async def _http_html(url: str) -> str | None:
    async with make_client() as client:
        resp = await client.get(url)
    if resp.status_code == 404:
        raise VendorError("not_found", "Good Smile Company has no product with that number.")
    if resp.status_code != 200:
        logger.info("goodsmile.com answered HTTP %s; trying a browser", resp.status_code)
        return None
    return resp.text


async def _browser_html(url: str, headless: bool) -> str:
    async with BROWSER_LOCK:
        async with async_playwright() as p:
            context = await launch_context(p, headless)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                for _ in range(6):
                    await page.wait_for_timeout(1500)
                    if YEN_RE.search(await page.inner_text("body")):
                        break
                return await page.content()
            finally:
                await context.close()


async def fetch(url: str, headless: bool = False) -> ScrapeResult:
    product_id = extract_product_id(url)
    normalized = normalized_url(product_id)
    key = key_for(product_id)

    parsed: GscPage | None = None
    try:
        html = await _http_html(normalized)
        if html:
            parsed = parse_html(html, normalized)
    except VendorError:
        raise
    except Exception as exc:  # network trouble: the browser may still work
        logger.info("Plain request to goodsmile.com failed (%s); trying a browser", exc)

    if parsed is None or parsed.price_jpy is None:
        html = await _browser_html(normalized, headless)
        parsed = parse_html(html, normalized)
        if parsed.price_jpy is None and any(m in html.lower() for m in CHALLENGE_MARKERS):
            raise VendorError("security_check", "Good Smile Company showed a security check.")

    if parsed.title is None and parsed.price_jpy is None:
        raise VendorError("page_unreadable", "That page did not look like a Good Smile Company product.")

    warnings: list[str] = []
    if parsed.price_jpy is None:
        warnings.append("price_not_found")
    if parsed.title is None:
        warnings.append("name_not_found")
    if parsed.release_date is None:
        warnings.append("release_not_found")

    return ScrapeResult(
        vendor=NAME,
        key=key,
        name=parsed.title or key,
        url=normalized,
        price_jpy=parsed.price_jpy,
        image_url=parsed.image_url,
        image_filename=await download_image(parsed.image_url, key, "https://www.goodsmile.com/"),
        release_label=parsed.release_label,
        release_date=parsed.release_date,
        payment_deadline_hint=estimate_payment_date(parsed.release_date),
        warnings=warnings,
    )
