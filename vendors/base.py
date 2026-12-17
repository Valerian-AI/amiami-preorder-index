"""Pieces shared by every shop adapter."""

from __future__ import annotations

import asyncio
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from config import BROWSER, BROWSER_PATH, IMAGES_DIR, PROFILE_DIR

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
MONTH_ABBRS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Set by tests to answer HTTP requests without a network.
HTTP_TRANSPORT: httpx.AsyncBaseTransport | None = None

# Only one browser window may use the saved profile at a time.
BROWSER_LOCK = asyncio.Lock()


class VendorError(Exception):
    """A problem the user can understand. `code` is a stable id the UI translates."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


@dataclass
class ScrapeResult:
    vendor: str
    key: str  # unique item id: AmiAmi gcode, or "GSC-<product id>"
    name: str
    url: str
    price_jpy: int | None  # None means "could not be read", never a guessed 0
    image_url: str | None = None
    image_filename: str | None = None
    release_label: str | None = None
    release_date: str | None = None
    payment_deadline_hint: str | None = None
    warnings: list[str] = field(default_factory=list)


def make_client(**kwargs) -> httpx.AsyncClient:
    kwargs.setdefault("timeout", 20.0)
    kwargs.setdefault("follow_redirects", True)
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    headers.update(kwargs.pop("headers", {}))
    return httpx.AsyncClient(transport=HTTP_TRANSPORT, headers=headers, **kwargs)


def month_label_and_date(year: int, month: int) -> tuple[str, str]:
    """(Jan-2027, 2027-01-01) for a release month."""
    return f"{MONTH_ABBRS[month - 1]}-{year}", f"{year}-{month:02d}-01"


async def download_image(url: str | None, key: str, referer: str) -> str | None:
    """Save a product image into the images folder and return its file name."""
    if not url or not url.startswith("http"):
        return None
    lowered = url.lower().split("?")[0]
    ext = next((e for e in (".png", ".webp", ".jpeg", ".jpg") if lowered.endswith(e)), ".jpg")
    filename = f"{key}{ext}"
    dest = (IMAGES_DIR / filename).resolve()
    if dest.parent != IMAGES_DIR.resolve():  # never write outside the images folder
        return None
    try:
        async with make_client(headers={"Referer": referer}) as client:
            resp = await client.get(url)
        if resp.status_code == 200 and resp.content and resp.headers.get("content-type", "").startswith("image/"):
            dest.write_bytes(resp.content)
            return filename
    except httpx.HTTPError:
        pass
    return None


def browser_channels() -> list[str | None]:
    """Which browsers to try, in order. None means Playwright's own Chromium."""
    if BROWSER:
        return [None if BROWSER == "chromium" else BROWSER]
    if sys.platform.startswith("win"):
        return ["msedge", "chrome", None]  # Edge ships with every Windows 10/11
    return [None, "chrome"]


async def launch_context(playwright, headless: bool):
    """Open a persistent browser window, using whichever installed browser works."""
    last_error: Exception | None = None
    channels = [None] if BROWSER_PATH else browser_channels()
    for channel in channels:
        profile = PROFILE_DIR if channel is None else PROFILE_DIR / channel
        profile.mkdir(parents=True, exist_ok=True)
        options = {
            "user_data_dir": str(profile),
            "headless": headless,
            "viewport": {"width": 1366, "height": 900},
        }
        if BROWSER_PATH:
            options["executable_path"] = BROWSER_PATH
        elif channel:
            options["channel"] = channel
        try:
            return await playwright.chromium.launch_persistent_context(**options)
        except Exception as exc:  # browser missing or profile unusable: try the next one
            last_error = exc
    raise VendorError("browser_unavailable", str(last_error or "No browser found"))


def clean_spaces(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def safe_key(key: str) -> bool:
    return bool(re.match(r"^[A-Za-z0-9][A-Za-z0-9-]{2,63}$", key))


def images_path(filename: str) -> Path:
    return IMAGES_DIR / filename
