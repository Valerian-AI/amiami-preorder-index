import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from dateutil import parser as date_parser
from playwright.async_api import async_playwright

BASE_DIR = Path(__file__).parent
IMAGES_DIR = BASE_DIR / "static" / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
PROFILE_DIR = BASE_DIR / ".pw-profile"
PROFILE_DIR.mkdir(parents=True, exist_ok=True)

GENERIC_TITLE_PATTERNS = [
    r"^\s*amiami\s*\[character\s*&\s*hobby\s*shop\]\s*$",
    r"^\s*amiami\s*$",
    r"^\s*just a moment\.{0,3}\s*$",
]

# A gcode is only letters, digits and dashes (e.g. FIGURE-123456). Anything else is rejected,
# because the code is used in file names and URLs.
GCODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,63}$")

MONTH_ABBRS = {
    "jan", "feb", "mar", "apr", "may", "jun",
    "jul", "aug", "sep", "oct", "nov", "dec",
}
MONTH_YEAR_RE = re.compile(r"\b([A-Za-z]{3})-(\d{4})\b")
LABELLED_RELEASE_RE = re.compile(r"Release\s*Date\s*[:：]?\s*([A-Za-z]{3}-\d{4})", re.I)
PRICE_RE = re.compile(r"(\d[\d,]{2,8})\s*JPY")
CHALLENGE_MARKERS = ("just a moment", "verify you are human", "checking your browser")


def is_generic_store_title(text: str | None) -> bool:
    if not text:
        return True
    cleaned = " ".join(text.split()).strip()
    if not cleaned:
        return True
    low = cleaned.lower()
    if low == "amiami [character & hobby shop]":
        return True
    for pat in GENERIC_TITLE_PATTERNS:
        if re.match(pat, low, re.I):
            return True
    return False


def clean_figure_title(raw: str | None, gcode: str) -> str:
    if not raw:
        return gcode
    text = " ".join(raw.split()).strip()
    # Strip trailing store suffixes if attached to a figure title
    text = re.sub(r"\s*[-–|]\s*AmiAmi\s*\[Character\s*&\s*Hobby\s*Shop\]\s*$", "", text, flags=re.I)
    text = re.sub(r"\s*\|\s*AmiAmi.*$", "", text, flags=re.I)
    text = re.sub(r"\s*-\s*AmiAmi\s*$", "", text, flags=re.I)
    text = text.strip()
    if is_generic_store_title(text):
        return gcode
    return text


def extract_gcode(url: str) -> str:
    parsed = urlparse(url.strip())
    qs = parse_qs(parsed.query)
    candidate = ""
    if "gcode" in qs and qs["gcode"]:
        candidate = qs["gcode"][0].strip().upper()
    else:
        match = re.search(r"(FIGURE|NEOD|GOODS|TOY|CARD|GAME|BOOK)-[A-Z0-9-]+", url, re.I)
        if match:
            candidate = match.group(0).upper()
    if not GCODE_RE.match(candidate):
        raise ValueError("Could not find a valid AmiAmi gcode in the provided URL.")
    return candidate


def _month_year_to_label_and_date(text: str) -> tuple[str, str]:
    dt = date_parser.parse(text, default=datetime(date.today().year, 1, 1))
    return dt.strftime("%b-%Y"), dt.strftime("%Y-%m-01")


def parse_release_date(raw_text: str | None) -> tuple[str | None, str | None]:
    """Parse a short, user-typed release label such as 'Dec-2026' or 'December 2026'.

    If it cannot be understood as a date, the typed text itself (max 20 chars) is kept
    as the label with no date. Do NOT use this on whole-page text; use
    extract_release_from_page() for scraped pages.
    """
    if not raw_text:
        return None, None
    cleaned = raw_text.strip()
    match = MONTH_YEAR_RE.search(cleaned)
    target_str = match.group(0) if match else cleaned
    try:
        return _month_year_to_label_and_date(target_str)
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
        # Fall back to the first "Mon-YYYY" that really starts with a month name,
        # so codes like "TOY-1234" are not mistaken for dates.
        candidates = [
            m.group(0)
            for m in MONTH_YEAR_RE.finditer(body_text)
            if m.group(1).lower() in MONTH_ABBRS
        ][:1]

    for candidate in candidates:
        try:
            return _month_year_to_label_and_date(candidate)
        except (ValueError, OverflowError):
            continue
    return None, None


def looks_like_challenge_page(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in CHALLENGE_MARKERS)


async def extract_real_figure_name(page, gcode: str) -> str:
    selectors = [
        ".product_detail h2",
        ".product_detail h1",
        ".product_detail .heading",
        "h2.heading_product_title",
        "h1.heading_product_title",
        "meta[property='og:title']",
        "h1",
        "h2",
    ]
    for sel in selectors:
        loc = page.locator(sel)
        count = await loc.count()
        for idx in range(min(count, 5)):
            el = loc.nth(idx)
            if sel.startswith("meta"):
                raw = await el.get_attribute("content")
            else:
                raw = await el.inner_text()
            candidate = clean_figure_title(raw, gcode)
            if candidate != gcode and not is_generic_store_title(candidate):
                return candidate

    # Fallback: scan lines in body text for a descriptive line near the product code or price
    body_text = await page.inner_text("body")
    lines = [" ".join(ln.split()).strip() for ln in body_text.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 8 and gcode.lower() not in ln.lower()]
    for ln in lines:
        if is_generic_store_title(ln):
            continue
        if re.search(r"\b(scale|figure|nendoroid|figma|complete|ver\.|edition|pre-owned)\b", ln, re.I):
            return clean_figure_title(ln, gcode)

    page_title = await page.title()
    return clean_figure_title(page_title, gcode)


async def extract_price_jpy(page, body_text: str) -> int | None:
    """Read the item price. Prefers the product block, then the whole page.

    Returns None (not 0) when no price is found so callers never save a fake price.
    """
    texts: list[str] = []
    detail = page.locator(".product_detail")
    if await detail.count() > 0:
        try:
            texts.append(await detail.first.inner_text())
        except Exception:
            pass
    texts.append(body_text)

    for text in texts:
        match = PRICE_RE.search(text)
        if match:
            value = int(match.group(1).replace(",", ""))
            if value > 0:
                return value
    return None


async def fetch_amiami_item(url: str, headless: bool = False) -> dict:
    gcode = extract_gcode(url)
    normalized_url = f"https://www.amiami.com/eng/detail/?gcode={gcode}"
    warnings: list[str] = []

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=headless,
            viewport={"width": 1366, "height": 900},
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(normalized_url, wait_until="domcontentloaded", timeout=60000)

            for _ in range(6):
                await page.wait_for_timeout(2000)
                body_probe = await page.inner_text("body")
                if "JPY" in body_probe or re.search(r"\b[A-Za-z]{3}-\d{4}\b", body_probe):
                    break

            body_text = await page.inner_text("body")
            price_jpy = await extract_price_jpy(page, body_text)

            if price_jpy is None and looks_like_challenge_page(body_text):
                raise RuntimeError(
                    "AmiAmi showed a security check instead of the product page. "
                    "Complete the check in the browser window (keep headless off) and try again."
                )

            title = await extract_real_figure_name(page, gcode)
            release_label, release_date = extract_release_from_page(body_text)

            img_url = None
            for sel in [
                ".product_detail img[src*='amiami.com']",
                ".img_box img",
                "img[src*='/images/product/']",
                "img[src*='amiami']",
            ]:
                loc = page.locator(sel).first
                if await loc.count() > 0:
                    src = await loc.get_attribute("src")
                    if src and src.startswith("http"):
                        img_url = src
                        break
        finally:
            await context.close()

    if price_jpy is None:
        warnings.append("Price not found on the page; no price was saved. Enter it by hand if needed.")
    if title == gcode:
        warnings.append("Figure name not found; showing the product code instead.")
    if release_date is None:
        warnings.append("Release month not found; set it by hand if needed.")

    image_filename = None
    if img_url:
        ext = ".jpg"
        for candidate in [".png", ".webp", ".jpeg", ".jpg"]:
            if candidate in img_url.lower():
                ext = candidate
                break
        filename = f"{gcode}{ext}"
        dest = (IMAGES_DIR / filename).resolve()
        if dest.parent == IMAGES_DIR.resolve():
            try:
                headers = {
                    "Referer": "https://www.amiami.com/",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                }
                async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
                    resp = await client.get(img_url)
                    content_type = resp.headers.get("content-type", "")
                    if resp.status_code == 200 and resp.content and content_type.startswith("image/"):
                        dest.write_bytes(resp.content)
                        image_filename = filename
            except Exception:
                pass

    return {
        "gcode": gcode,
        "name": title,
        "url": normalized_url,
        "image_filename": image_filename,
        "price_jpy": price_jpy,  # None when the price could not be read
        "release_label": release_label,
        "release_date": release_date,
        "warnings": warnings,
    }
