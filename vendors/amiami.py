"""AmiAmi (amiami.com). Needs a real browser window because of its security check."""

from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import parse_qs, urlparse

from dateutil import parser as date_parser
from playwright.async_api import async_playwright

from .base import (
    BROWSER_LOCK,
    MONTH_ABBRS,
    ScrapeResult,
    VendorError,
    clean_spaces,
    download_image,
    launch_context,
    month_label_and_date,
)

NAME = "amiami"
LABEL = "AmiAmi"
EXAMPLE = "https://www.amiami.com/eng/detail/?gcode=FIGURE-123456"

GENERIC_TITLE_PATTERNS = [
    r"^\s*amiami\s*\[character\s*&\s*hobby\s*shop\]\s*$",
    r"^\s*amiami\s*$",
    r"^\s*just a moment\.{0,3}\s*$",
]
# A gcode is only letters, digits and dashes (e.g. FIGURE-123456). Anything else is rejected,
# because the code ends up in file names and URLs.
GCODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,63}$")
BARE_CODE_RE = re.compile(r"^(FIGURE|NEOD|GOODS|TOY|CARD|GAME|BOOK)-[A-Z0-9-]+$", re.I)
CODE_IN_TEXT_RE = re.compile(r"(FIGURE|NEOD|GOODS|TOY|CARD|GAME|BOOK)-[A-Z0-9-]+", re.I)

MONTH_NAMES = {m.lower() for m in MONTH_ABBRS}
MONTH_YEAR_RE = re.compile(r"\b([A-Za-z]{3})-(\d{4})\b")
LABELLED_RELEASE_RE = re.compile(r"Release\s*Date\s*[:：]?\s*([A-Za-z]{3}-\d{4})", re.I)
PRICE_RE = re.compile(r"(\d[\d,]{2,8})\s*JPY")
CHALLENGE_MARKERS = ("just a moment", "verify you are human", "checking your browser")


def matches(url: str) -> bool:
    text = (url or "").strip()
    if BARE_CODE_RE.match(text):
        return True
    host = (urlparse(text).hostname or "").lower()
    return host == "amiami.com" or host.endswith(".amiami.com") or host == "amiami.jp" or host.endswith(".amiami.jp")


def is_generic_store_title(text: str | None) -> bool:
    cleaned = clean_spaces(text)
    if not cleaned:
        return True
    low = cleaned.lower()
    return any(re.match(pat, low, re.I) for pat in GENERIC_TITLE_PATTERNS)


def clean_figure_title(raw: str | None, gcode: str) -> str:
    text = clean_spaces(raw)
    if not text:
        return gcode
    text = re.sub(r"\s*[-–|]\s*AmiAmi\s*\[Character\s*&\s*Hobby\s*Shop\]\s*$", "", text, flags=re.I)
    text = re.sub(r"\s*\|\s*AmiAmi.*$", "", text, flags=re.I)
    text = re.sub(r"\s*-\s*AmiAmi\s*$", "", text, flags=re.I).strip()
    return gcode if is_generic_store_title(text) else text


def extract_gcode(url: str) -> str:
    text = (url or "").strip()
    if BARE_CODE_RE.match(text):
        candidate = text.upper()
    else:
        qs = parse_qs(urlparse(text).query)
        if qs.get("gcode"):
            candidate = qs["gcode"][0].strip().upper()
        else:
            found = CODE_IN_TEXT_RE.search(text)
            candidate = found.group(0).upper() if found else ""
    if not GCODE_RE.match(candidate):
        raise VendorError("invalid_url", "Could not find a valid AmiAmi gcode in the provided URL.")
    return candidate


def normalized_url(gcode: str) -> str:
    return f"https://www.amiami.com/eng/detail/?gcode={gcode}"


def _month_year(text: str) -> tuple[str, str]:
    dt = date_parser.parse(text, default=datetime(date.today().year, 1, 1))
    return month_label_and_date(dt.year, dt.month)


def parse_release_date(raw_text: str | None) -> tuple[str | None, str | None]:
    """Parse a short, user-typed release label such as 'Dec-2026' or 'December 2026'.

    If it cannot be read as a date, the typed text itself (max 20 chars) is kept as the label
    with no date. Do NOT use this on whole-page text; use extract_release_from_page().
    """
    if not raw_text:
        return None, None
    cleaned = raw_text.strip()
    match = MONTH_YEAR_RE.search(cleaned)
    try:
        return _month_year(match.group(0) if match else cleaned)
    except (ValueError, OverflowError):
        return cleaned[:20], None


def extract_release_from_page(body_text: str | None) -> tuple[str | None, str | None]:
    """Find the release month in scraped page text. Returns (None, None) if absent."""
    if not body_text:
        return None, None
    labelled = LABELLED_RELEASE_RE.search(body_text)
    if labelled:
        candidates = [labelled.group(1)]
    else:
        # First "Mon-YYYY" that really starts with a month name, so "TOY-1234" is not a date.
        candidates = [m.group(0) for m in MONTH_YEAR_RE.finditer(body_text) if m.group(1).lower() in MONTH_NAMES][:1]
    for candidate in candidates:
        try:
            return _month_year(candidate)
        except (ValueError, OverflowError):
            continue
    return None, None


def parse_price(text: str) -> int | None:
    match = PRICE_RE.search(text or "")
    if not match:
        return None
    value = int(match.group(1).replace(",", ""))
    return value if value > 0 else None


def looks_like_challenge_page(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in CHALLENGE_MARKERS)


async def _real_figure_name(page, gcode: str) -> str:
    selectors = [
        ".product_detail h2", ".product_detail h1", ".product_detail .heading",
        "h2.heading_product_title", "h1.heading_product_title",
        "meta[property='og:title']", "h1", "h2",
    ]
    for sel in selectors:
        loc = page.locator(sel)
        for idx in range(min(await loc.count(), 5)):
            el = loc.nth(idx)
            raw = await el.get_attribute("content") if sel.startswith("meta") else await el.inner_text()
            candidate = clean_figure_title(raw, gcode)
            if candidate != gcode and not is_generic_store_title(candidate):
                return candidate

    body_text = await page.inner_text("body")
    lines = [clean_spaces(ln) for ln in body_text.splitlines()]
    for ln in (ln for ln in lines if len(ln) >= 8 and gcode.lower() not in ln.lower()):
        if is_generic_store_title(ln):
            continue
        if re.search(r"\b(scale|figure|nendoroid|figma|complete|ver\.|edition|pre-owned)\b", ln, re.I):
            return clean_figure_title(ln, gcode)
    return clean_figure_title(await page.title(), gcode)


async def _price_from_page(page, body_text: str) -> int | None:
    """Prefer the product block, then the whole page. None (not 0) when nothing is found."""
    texts: list[str] = []
    detail = page.locator(".product_detail")
    if await detail.count() > 0:
        try:
            texts.append(await detail.first.inner_text())
        except Exception:
            pass
    texts.append(body_text)
    for text in texts:
        price = parse_price(text)
        if price:
            return price
    return None


async def scrape_page(page_url: str, gcode: str, headless: bool = False) -> dict:
    """Load one product page in a real browser and read what we need from it."""
    async with BROWSER_LOCK:
        async with async_playwright() as p:
            context = await launch_context(p, headless)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
                for _ in range(6):
                    await page.wait_for_timeout(2000)
                    probe = await page.inner_text("body")
                    if "JPY" in probe or re.search(r"\b[A-Za-z]{3}-\d{4}\b", probe):
                        break

                body_text = await page.inner_text("body")
                price = await _price_from_page(page, body_text)
                if price is None and looks_like_challenge_page(body_text):
                    raise VendorError(
                        "security_check",
                        "AmiAmi showed a security check instead of the product page.",
                    )
                title = await _real_figure_name(page, gcode)
                release_label, release_date = extract_release_from_page(body_text)

                image_url = None
                for sel in [
                    ".product_detail img[src*='amiami.com']", ".img_box img",
                    "img[src*='/images/product/']", "img[src*='amiami']",
                ]:
                    loc = page.locator(sel).first
                    if await loc.count() > 0:
                        src = await loc.get_attribute("src")
                        if src and src.startswith("http"):
                            image_url = src
                            break
            finally:
                await context.close()
    return {
        "price": price,
        "title": title,
        "release_label": release_label,
        "release_date": release_date,
        "image_url": image_url,
    }


async def fetch(url: str, headless: bool = False) -> ScrapeResult:
    gcode = extract_gcode(url)
    normalized = normalized_url(gcode)
    page = await scrape_page(normalized, gcode, headless)
    price, title = page["price"], page["title"]
    release_label, release_date, image_url = page["release_label"], page["release_date"], page["image_url"]

    warnings: list[str] = []
    if price is None:
        warnings.append("price_not_found")
    if title == gcode:
        warnings.append("name_not_found")
    if release_date is None:
        warnings.append("release_not_found")

    return ScrapeResult(
        vendor=NAME,
        key=gcode,
        name=title,
        url=normalized,
        price_jpy=price,
        image_url=image_url,
        image_filename=await download_image(image_url, gcode, "https://www.amiami.com/"),
        release_label=release_label,
        release_date=release_date,
        warnings=warnings,
    )
