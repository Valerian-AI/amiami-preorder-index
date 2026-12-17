"""Shared test setup. Tests never touch the real network or the user's real data."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

# Must happen before the app modules are imported: all data goes to a throw-away folder.
_TMP = tempfile.mkdtemp(prefix="fpi-tests-")
os.environ["FPI_DATA_DIR"] = _TMP
for _name in ("FPI_DEFAULT_ORDERED_BY", "AMIAMI_DEFAULT_ORDERED_BY", "FPI_BROWSER", "AMIAMI_BROWSER"):
    os.environ.pop(_name, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import config  # noqa: E402
import database  # noqa: E402
import fx  # noqa: E402
import vendors  # noqa: E402
import vendors.base as vbase  # noqa: E402
from vendors.base import ScrapeResult  # noqa: E402

RATES = {"USD": 0.0066, "EUR": 0.0057, "GBP": 0.0049, "MXN": 0.12, "CAD": 0.0091, "BRL": 0.036}
NAMES = {"USD": "United States Dollar", "EUR": "Euro", "GBP": "British Pound", "MXN": "Mexican Peso",
         "JPY": "Japanese Yen", "CAD": "Canadian Dollar", "BRL": "Brazilian Real"}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def clean_state():
    """Fresh database, empty caches and no network for every test."""
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(config.DB_PATH) + suffix).unlink(missing_ok=True)
    for f in config.IMAGES_DIR.glob("*"):
        f.unlink()
    database.init_db()
    fx.reset_memory()
    fx.TRANSPORT = None
    vbase.HTTP_TRANSPORT = None
    yield
    fx.TRANSPORT = None
    vbase.HTTP_TRANSPORT = None


@pytest.fixture
def fx_net():
    """Fake exchange-rate service. Tweak `net["down"]` / `net["rates"]` inside a test."""
    net = {"calls": [], "down": set(), "rates": dict(RATES), "names": dict(NAMES)}

    def handler(request: httpx.Request) -> httpx.Response:
        net["calls"].append(str(request.url))
        if request.url.host in net["down"]:
            return httpx.Response(500, text="down")
        if request.url.path.endswith("/latest"):
            wanted = request.url.params.get("symbols", "").split(",")
            rates = {s: net["rates"][s] for s in wanted if s in net["rates"]}
            return httpx.Response(200, json={"amount": 1.0, "base": "JPY", "date": "2026-12-12", "rates": rates})
        if request.url.path.endswith("/currencies"):
            return httpx.Response(200, json=net["names"])
        return httpx.Response(404)

    fx.TRANSPORT = httpx.MockTransport(handler)
    return net


@pytest.fixture
def client(fx_net):
    from main import app

    with TestClient(app) as c:
        yield c


def make_result(key="FIGURE-100001", name="Figure A", price=10000, vendor="amiami", **kw) -> ScrapeResult:
    return ScrapeResult(
        vendor=vendor, key=key, name=name,
        url=kw.pop("url", f"https://www.amiami.com/eng/detail/?gcode={key}"),
        price_jpy=price, **kw,
    )


@pytest.fixture
def scrape(monkeypatch):
    """Replace the shop adapters. `scrape.next = make_result(...)` or `scrape.error = VendorError(...)`."""

    class Stub:
        next: ScrapeResult | None = None
        error: Exception | None = None
        calls: list[str] = []

    stub = Stub()
    stub.calls = []

    async def fake_fetch(url, headless=False):
        stub.calls.append(url)
        if stub.error:
            raise stub.error
        return stub.next

    monkeypatch.setattr(vendors, "fetch_item", fake_fetch)
    return stub
