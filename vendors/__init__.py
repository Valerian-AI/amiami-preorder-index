"""Shop adapters. Each module offers: NAME, LABEL, EXAMPLE, matches(url) and fetch(url)."""

from __future__ import annotations

from . import amiami, goodsmile
from .base import ScrapeResult, VendorError

VENDORS = [amiami, goodsmile]
SUPPORTED_LABELS = ", ".join(v.LABEL for v in VENDORS)


def detect_vendor(url: str):
    """Pick the adapter for a pasted product link."""
    text = (url or "").strip()
    if not text:
        raise VendorError("invalid_url", "Paste a product link first.")
    for vendor in VENDORS:
        if vendor.matches(text):
            return vendor
    raise VendorError("unsupported_url", f"Supported shops: {SUPPORTED_LABELS}.")


async def fetch_item(url: str, headless: bool = False) -> ScrapeResult:
    return await detect_vendor(url).fetch(url.strip(), headless)


def vendor_label(name: str) -> str:
    for vendor in VENDORS:
        if vendor.NAME == name:
            return vendor.LABEL
    return name


def vendor_catalog() -> list[dict]:
    return [{"id": v.NAME, "label": v.LABEL, "example": v.EXAMPLE} for v in VENDORS]


__all__ = ["VENDORS", "ScrapeResult", "VendorError", "detect_vendor", "fetch_item", "vendor_catalog", "vendor_label"]
