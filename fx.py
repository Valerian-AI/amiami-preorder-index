"""Exchange rates for the display currencies.

All prices are stored in JPY. For the currencies the user picked in Settings we fetch
"1 JPY = x" once from Frankfurter (free, no key). The last good answer is remembered in the
database, so an offline start still uses real (if older) rates and says so.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from config import FX_API_BASES
from database import get_connection, get_setting, set_setting

logger = logging.getLogger("fpi.fx")

REFRESH_AFTER = timedelta(hours=6)
STALE_AFTER = timedelta(hours=24)
CURRENCY_LIST_TTL = timedelta(days=7)
REQUEST_TIMEOUT = 6.0

# Set by tests to answer requests without a network.
TRANSPORT: httpx.AsyncBaseTransport | None = None

# Currencies published by the ECB, which is what Frankfurter serves. Used before the live
# list has ever been fetched.
FALLBACK_CURRENCIES = {
    "AUD": "Australian Dollar", "BGN": "Bulgarian Lev", "BRL": "Brazilian Real",
    "CAD": "Canadian Dollar", "CHF": "Swiss Franc", "CNY": "Chinese Renminbi Yuan",
    "CZK": "Czech Koruna", "DKK": "Danish Krone", "EUR": "Euro", "GBP": "British Pound",
    "HKD": "Hong Kong Dollar", "HUF": "Hungarian Forint", "IDR": "Indonesian Rupiah",
    "ILS": "Israeli New Sheqel", "INR": "Indian Rupee", "ISK": "Icelandic Króna",
    "KRW": "South Korean Won", "MXN": "Mexican Peso", "MYR": "Malaysian Ringgit",
    "NOK": "Norwegian Krone", "NZD": "New Zealand Dollar", "PHP": "Philippine Peso",
    "PLN": "Polish Złoty", "RON": "Romanian Leu", "SEK": "Swedish Krona",
    "SGD": "Singapore Dollar", "THB": "Thai Baht", "TRY": "Turkish Lira",
    "USD": "United States Dollar", "ZAR": "South African Rand",
}

# Rough "1 JPY = x" values, used only if rates were never fetched and the network is down.
# The UI flags them as offline rates.
FALLBACK_RATES = {
    "USD": 0.0066, "EUR": 0.0057, "GBP": 0.0049, "MXN": 0.12, "CAD": 0.0091,
    "AUD": 0.0102, "BRL": 0.036, "CHF": 0.0053, "CNY": 0.047, "KRW": 9.2,
    "SGD": 0.0086, "HKD": 0.052, "NZD": 0.0112, "SEK": 0.063, "NOK": 0.066,
    "DKK": 0.043, "PLN": 0.024, "INR": 0.56, "PHP": 0.38, "THB": 0.22,
}


@dataclass
class FxSnapshot:
    rates: dict[str, float | None]
    fetched_at: datetime | None
    source: str  # "live", "cache" or "fallback"

    @property
    def stale(self) -> bool:
        if self.source == "fallback" or self.fetched_at is None:
            return True
        return datetime.now(UTC) - self.fetched_at > STALE_AFTER

    def convert(self, amount_jpy: float, currency: str) -> float | None:
        rate = self.rates.get(currency)
        if rate is None:
            return None
        return round(float(amount_jpy) * rate, 2)

    def convert_all(self, amount_jpy: float) -> dict[str, float | None]:
        return {cur: self.convert(amount_jpy, cur) for cur in self.rates}


# In-memory copy of the last good answer: {"fetched_at": datetime, "rates": {cur: rate}}
_memory: dict = {"fetched_at": None, "rates": {}}


def reset_memory() -> None:
    """Forget the in-memory cache (used by tests)."""
    _memory["fetched_at"] = None
    _memory["rates"] = {}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=REQUEST_TIMEOUT, transport=TRANSPORT, follow_redirects=True)


async def _fetch_live(currencies: list[str]) -> dict[str, float] | None:
    """Ask each source in turn for "1 JPY = x" for every wanted currency."""
    if not currencies:
        return {}
    params = {"base": "JPY", "symbols": ",".join(currencies)}
    async with _client() as client:
        for base in FX_API_BASES:
            try:
                resp = await client.get(f"{base}/latest", params=params)
                if resp.status_code != 200:
                    logger.info("Exchange-rate source %s answered HTTP %s", base, resp.status_code)
                    continue
                raw = resp.json().get("rates", {})
                rates = {cur: float(raw[cur]) for cur in currencies if float(raw.get(cur, 0)) > 0}
                if len(rates) == len(currencies):
                    return rates
                logger.info("Exchange-rate source %s did not return every currency", base)
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                logger.info("Exchange-rate source %s failed: %s", base, exc)
    return None


def _load_db_cache() -> tuple[datetime | None, dict[str, float]]:
    try:
        with get_connection() as conn:
            raw = get_setting(conn, "fx_cache")
        if not raw:
            return None, {}
        data = json.loads(raw)
        fetched = datetime.fromisoformat(data["fetched_at"])
        rates = {k: float(v) for k, v in data["rates"].items()}
        return fetched, rates
    except (ValueError, KeyError, TypeError):
        return None, {}


def _save_db_cache(fetched_at: datetime, rates: dict[str, float]) -> None:
    with get_connection() as conn:
        set_setting(conn, "fx_cache", json.dumps({"fetched_at": fetched_at.isoformat(), "rates": rates}))
        conn.commit()


async def get_rates(currencies: list[str], force: bool = False) -> FxSnapshot:
    """Return "1 JPY = x" for each wanted currency, preferring fresh data."""
    wanted = sorted(set(currencies))
    now = datetime.now(UTC)

    if not _memory["fetched_at"]:
        fetched, rates = _load_db_cache()
        if fetched:
            _memory["fetched_at"], _memory["rates"] = fetched, rates

    fresh_enough = (
        _memory["fetched_at"] is not None
        and now - _memory["fetched_at"] < REFRESH_AFTER
        and all(cur in _memory["rates"] for cur in wanted)
    )
    if fresh_enough and not force:
        return FxSnapshot({c: _memory["rates"][c] for c in wanted}, _memory["fetched_at"], "live")

    live = await _fetch_live(wanted)
    if live is not None:
        merged = {**_memory["rates"], **live}
        _memory["fetched_at"], _memory["rates"] = now, merged
        _save_db_cache(now, merged)
        return FxSnapshot({c: live[c] for c in wanted}, now, "live")

    # Network failed: use what we remember, then the rough built-in table.
    remembered = {c: _memory["rates"].get(c) for c in wanted}
    if _memory["fetched_at"] and all(v is not None for v in remembered.values()):
        return FxSnapshot(remembered, _memory["fetched_at"], "cache")
    mixed = {c: remembered[c] if remembered[c] is not None else FALLBACK_RATES.get(c) for c in wanted}
    return FxSnapshot(mixed, None, "fallback")


async def get_supported_currencies() -> list[dict]:
    """Currencies the user can choose from, as [{"code", "name"}], without JPY."""
    names: dict[str, str] | None = None
    with get_connection() as conn:
        raw = get_setting(conn, "fx_currencies")
    if raw:
        try:
            data = json.loads(raw)
            age = datetime.now(UTC) - datetime.fromisoformat(data["fetched_at"])
            if age < CURRENCY_LIST_TTL and data.get("names"):
                names = data["names"]
        except (ValueError, KeyError, TypeError):
            names = None

    if names is None:
        async with _client() as client:
            for base in FX_API_BASES:
                try:
                    resp = await client.get(f"{base}/currencies")
                    if resp.status_code == 200:
                        fetched = {str(k).upper(): str(v) for k, v in resp.json().items()}
                        if fetched:
                            names = fetched
                            with get_connection() as conn:
                                set_setting(
                                    conn,
                                    "fx_currencies",
                                    json.dumps({"fetched_at": datetime.now(UTC).isoformat(), "names": names}),
                                )
                                conn.commit()
                            break
                except (httpx.HTTPError, ValueError, AttributeError) as exc:
                    logger.info("Currency list from %s failed: %s", base, exc)
    names = names or FALLBACK_CURRENCIES
    return [{"code": c, "name": n} for c, n in sorted(names.items()) if c != "JPY"]
