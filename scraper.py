import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from dateutil import parser as date_parser
import httpx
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
    if "gcode" in qs and qs["gcode"]:
        return qs["gcode"][0].strip().upper()
    match = re.search(r"(FIGURE|NEOD|GOODS|TOY|CARD|GAME|BOOK)-[A-Z0-9-]+", url, re.I)
    if match:
        return match.group(0).upper()
    raise ValueError("Could not find a valid AmiAmi gcode in the provided URL.")


def parse_release_date(raw_text: str | None) -> tuple[str | None, str | None]:
    if not raw_text:
        return None, None
    cleaned = raw_text.strip()
    match = re.search(r"\b([A-Za-z]{3})-(\d{4})\b", cleaned)
    target_str = match.group(0) if match else cleaned
    try:
        dt = date_parser.parse(target_str, default=datetime(2027, 1, 1))
        iso_date = dt.strftime("%Y-%m-01")
        label = dt.strftime("%b-%Y")
        return label, iso_date
    except Exception:
        return cleaned[:20], None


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


async def fetch_amiami_item(url: str, headless: bool = False) -> dict:
    gcode = extract_gcode(url)
    normalized_url = f"https://www.amiami.com/eng/detail/?gcode={gcode}"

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
            title = await extract_real_figure_name(page, gcode)

            price_jpy = 0
            price_match = re.search(r"([\d,]{3,9})\s*JPY", body_text)
            if price_match:
                price_jpy = int(price_match.group(1).replace(",", ""))

            release_label, release_date = parse_release_date(body_text)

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

    image_filename = None
    if img_url:
        ext = ".jpg"
        for candidate in [".png", ".webp", ".jpeg", ".jpg"]:
            if candidate in img_url.lower():
                ext = candidate
                break
        filename = f"{gcode}{ext}"
        dest = IMAGES_DIR / filename
        try:
            headers = {
                "Referer": "https://www.amiami.com/",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            }
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
                resp = await client.get(img_url)
                if resp.status_code == 200 and resp.content and resp.content[:4] != b"<!DO":
                    dest.write_bytes(resp.content)
                    image_filename = filename
        except Exception:
            pass

    return {
        "gcode": gcode,
        "name": title,
        "url": normalized_url,
        "image_filename": image_filename,
        "price_jpy": price_jpy,
        "release_label": release_label,
        "release_date": release_date,
    }