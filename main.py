"""Figure Pre-Order Indexer: local web app (FastAPI + SQLite)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
import sys
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

if sys.platform.startswith("win"):
    # Playwright starts the browser as a subprocess, which needs the Proactor loop on Windows.
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

import fx
import reminders
import vendors
from config import (
    APP_DIR,
    APP_NAME,
    APP_VERSION,
    BACKUPS_DIR,
    DB_PATH,
    IMAGES_DIR,
    KOFI_URL,
    REPO_URL,
)
from database import (
    PAID_STATUSES,
    STATUSES,
    SettingsError,
    get_connection,
    init_db,
    load_settings,
    normalize_month,
    save_settings,
)
from i18n import load_strings
from vendors.amiami import parse_release_date
from vendors.base import VendorError

logger = logging.getLogger("fpi")

Status = Literal["Pre-Ordered", "Invoice Ready", "Paid", "Shipped", "Delivered"]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}


def _hostname(value: str) -> str:
    """Host part of "//host:port" or "http://host:port", lower-cased; "" if there is none."""
    try:
        return (urlsplit(value).hostname or "").lower()
    except ValueError:
        return ""


def api_error(status: int, code: str, message: str = "") -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message or code})


async def _warm_up_rates() -> None:
    try:
        await fx.get_rates(load_settings()["currencies"], force=True)
    except Exception as exc:  # never block start-up on the network
        logger.info("Could not fetch exchange rates at start-up: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    task = asyncio.create_task(_warm_up_rates())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def local_only_guard(request: Request, call_next):
    """The app has no login because it only listens on this computer. Refuse requests that
    other websites could make on the user's behalf (DNS rebinding and cross-site posts)."""
    if _hostname("//" + request.headers.get("host", "")) not in LOCAL_HOSTS:
        return JSONResponse({"detail": {"code": "forbidden_host", "message": "Forbidden host"}}, status_code=403)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        # Our own page always sends its real origin. "null" comes from sandboxed frames on other
        # sites, so it is refused as well. Tools like curl send no Origin and are fine.
        if origin is not None and _hostname(origin) not in LOCAL_HOSTS:
            return JSONResponse(
                {"detail": {"code": "forbidden_origin", "message": "Cross-site request blocked"}},
                status_code=403,
            )
    return await call_next(request)


app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
app.mount("/images", StaticFiles(directory=IMAGES_DIR), name="images")
templates = Jinja2Templates(directory=APP_DIR / "templates")


# --------------------------------------------------------------------------- models

class AddItemRequest(BaseModel):
    url: str = Field(min_length=3, max_length=2000)
    shipping_jpy: int = Field(0, ge=0)
    payment_deadline: str | None = None
    transit_days_min: int = Field(7, ge=0)
    transit_days_max: int = Field(21, ge=0)
    ordered_by: str = ""
    order_month: str = ""
    ordered_date: str = ""
    order_number: str = ""
    status: Status = "Pre-Ordered"
    headless: bool = False


class UpdateItemRequest(BaseModel):
    is_active: bool | None = None
    name: str | None = None
    custom_title: str | None = None
    price_jpy: int | None = Field(None, ge=0)
    shipping_jpy: int | None = Field(None, ge=0)
    release_label: str | None = None
    release_date: str | None = None
    payment_deadline: str | None = None
    transit_days_min: int | None = Field(None, ge=0)
    transit_days_max: int | None = Field(None, ge=0)
    order_number: str | None = None
    order_month: str | None = None
    ordered_date: str | None = None
    ordered_by: str | None = None
    notes: str | None = None
    status: Status | None = None


class SettingsRequest(BaseModel):
    language: str | None = None
    currencies: list[str] | None = None
    default_ordered_by: str | None = None
    reminder_days: int | None = None
    notifications: bool | None = None


# --------------------------------------------------------------------------- helpers

def _valid_day(value: str | None) -> str | None:
    """Accept YYYY-MM-DD or empty; anything else is rejected rather than stored."""
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise api_error(422, "invalid_date", f"Not a valid date: {value}") from None


def collapse_prices(prices: list[int]) -> list[int]:
    """Drop repeats so only real price changes remain (older versions saved every sync)."""
    out: list[int] = []
    for price in prices:
        if not out or out[-1] != price:
            out.append(price)
    return out


def price_change(prices: list[int]) -> dict | None:
    steps = collapse_prices(prices)
    if len(steps) < 2:
        return None
    return {
        "first": steps[0],
        "previous": steps[-2],
        "latest": steps[-1],
        "since_first": steps[-1] - steps[0],
        "last_change": steps[-1] - steps[-2],
        "changes": len(steps) - 1,
    }


def record_price(conn: sqlite3.Connection, key: str, price: int, when_iso: str) -> bool:
    """Save a price only if it differs from the last one saved, so history shows changes."""
    last = conn.execute(
        "SELECT price_jpy FROM price_history WHERE gcode = ? ORDER BY recorded_at DESC, id DESC LIMIT 1",
        (key,),
    ).fetchone()
    if last is not None and last["price_jpy"] == price:
        return False
    conn.execute(
        "INSERT INTO price_history (gcode, price_jpy, recorded_at) VALUES (?, ?, ?)", (key, price, when_iso)
    )
    return True


def order_year(item: dict) -> int | None:
    """Year an order belongs to: from order_month (YYYY-MM), else from ordered_date."""
    for key in ("order_month", "ordered_date"):
        value = (item.get(key) or "").strip()
        if len(value) >= 4 and value[:4].isdigit():
            return int(value[:4])
    return None


def enrich_item(row: dict, snapshot: fx.FxSnapshot, prices: list[int]) -> dict:
    today = date.today()
    subtotal = int(row["price_jpy"]) + int(row["shipping_jpy"])

    def days_until(value: str | None) -> int | None:
        try:
            return (date.fromisoformat(value) - today).days if value else None
        except ValueError:
            return None

    delivery_start = delivery_end = None
    if row["release_date"]:
        try:
            released = date.fromisoformat(row["release_date"])
            delivery_start = (released + timedelta(days=int(row["transit_days_min"]))).isoformat()
            delivery_end = (released + timedelta(days=int(row["transit_days_max"]))).isoformat()
        except ValueError:
            pass

    status = (row["status"] or "").strip() or "Pre-Ordered"
    vendor = row["vendor"] or "amiami"
    return {
        "id": row["id"],
        "gcode": row["gcode"],
        "vendor": vendor,
        "vendor_label": vendors.vendor_label(vendor),
        "name": row["name"],
        "display_name": (row["custom_title"] or "").strip() or row["name"],
        "custom_title": row["custom_title"] or "",
        "url": row["url"],
        "image_url": f"/images/{row['image_filename']}" if row["image_filename"] else None,
        "price_jpy": int(row["price_jpy"]),
        "shipping_jpy": int(row["shipping_jpy"]),
        "subtotal_jpy": subtotal,
        "converted": snapshot.convert_all(subtotal),
        "release_label": row["release_label"] or "",
        "release_date": row["release_date"] or "",
        "days_to_release": days_until(row["release_date"]),
        "payment_deadline": row["payment_deadline"] or "",
        "days_to_payment": days_until(row["payment_deadline"]),
        "delivery_start": delivery_start,
        "delivery_end": delivery_end,
        "transit_days_min": int(row["transit_days_min"]),
        "transit_days_max": int(row["transit_days_max"]),
        "is_active": bool(row["is_active"]),
        "status": status,
        "is_paid": status in PAID_STATUSES,
        "order_number": row["order_number"] or "",
        "order_month": row["order_month"] or "",
        "ordered_date": row["ordered_date"] or "",
        "ordered_by": row["ordered_by"] or "",
        "notes": row["notes"] or "",
        "last_synced": row["last_synced"] or "",
        "price_change": price_change(prices),
    }


def _fx_payload(snapshot: fx.FxSnapshot) -> dict:
    return {
        "base": "JPY",
        "rates": snapshot.rates,
        "fetched_at": snapshot.fetched_at.isoformat() if snapshot.fetched_at else None,
        "stale": snapshot.stale,
        "source": snapshot.source,
    }


# --------------------------------------------------------------------------- pages

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    settings = load_settings()
    context = {
        "lang": settings["language"],
        "strings": load_strings(settings["language"]),
        "app": {"name": APP_NAME, "version": APP_VERSION, "kofi": KOFI_URL, "repo": REPO_URL},
    }
    return templates.TemplateResponse(request=request, name="index.html", context=context)


@app.get("/api/health")
async def health():
    return {"app": "figure-preorder-indexer", "version": APP_VERSION}


# --------------------------------------------------------------------------- state

@app.get("/api/state")
async def get_state(refresh_fx: bool = False, unpaid_only: bool = False, year: int | None = None):
    with get_connection() as conn:
        settings = load_settings(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM items ORDER BY id DESC")]
        history: dict[str, list[int]] = {}
        for r in conn.execute("SELECT gcode, price_jpy FROM price_history ORDER BY gcode, recorded_at, id"):
            history.setdefault(r["gcode"], []).append(r["price_jpy"])

    snapshot = await fx.get_rates(settings["currencies"], force=refresh_fx)
    items = [enrich_item(r, snapshot, history.get(r["gcode"], [])) for r in rows]
    counted = [i for i in items if i["is_active"] and (not unpaid_only or not i["is_paid"])]

    buckets: dict[str, dict] = {}
    for item in counted:
        bucket = buckets.setdefault(item["order_month"], {"month": item["order_month"], "item_count": 0, "jpy": 0})
        bucket["item_count"] += 1
        bucket["jpy"] += item["subtotal_jpy"]
    # Months in order, with orders that have no month last.
    monthly = [
        {**b, "converted": snapshot.convert_all(b["jpy"])}
        for b in sorted(buckets.values(), key=lambda b: (b["month"] == "", b["month"]))
    ]

    total_items = counted if year is None else [i for i in counted if order_year(i) == year]
    total_jpy = sum(i["subtotal_jpy"] for i in total_items)

    return {
        "app": {"name": APP_NAME, "version": APP_VERSION, "kofi": KOFI_URL, "repo": REPO_URL},
        "settings": settings,
        "fx": _fx_payload(snapshot),
        "available_years": sorted({y for y in (order_year(i) for i in items) if y is not None}),
        "selected_year": year,
        "monthly_totals": monthly,
        "yearly_totals": {
            "active_count": len(total_items),
            "total_count": len(items),
            "jpy": total_jpy,
            "converted": snapshot.convert_all(total_jpy),
        },
        "reminders": reminders.compute_reminders(items, date.today(), settings["reminder_days"]),
        "vendors": vendors.vendor_catalog(),
        "statuses": list(STATUSES),
        "items": items,
    }


# --------------------------------------------------------------------------- settings

@app.get("/api/settings")
async def get_settings():
    return load_settings()


@app.put("/api/settings")
async def put_settings(payload: SettingsRequest):
    try:
        saved = save_settings(payload.model_dump(exclude_none=True))
    except SettingsError as exc:
        raise api_error(422, str(exc)) from None
    if "currencies" in payload.model_dump(exclude_none=True):
        await fx.get_rates(saved["currencies"])  # fetch the new currencies right away
    return saved


@app.get("/api/currencies")
async def get_currencies():
    return await fx.get_supported_currencies()


# --------------------------------------------------------------------------- items

@app.post("/api/items")
async def add_item(payload: AddItemRequest):
    deadline = _valid_day(payload.payment_deadline)  # check cheap things before opening a browser
    try:
        scraped = await vendors.fetch_item(payload.url, headless=payload.headless)
    except VendorError as exc:
        raise api_error(400, exc.code, exc.message) from None
    except Exception as exc:  # browser or network trouble we did not anticipate
        logger.exception("Fetching %s failed", payload.url)
        raise api_error(400, "fetch_failed", f"{type(exc).__name__}: {str(exc).strip() or repr(exc)}") from None

    settings = load_settings()
    warnings = list(scraped.warnings)
    if not deadline and scraped.payment_deadline_hint:
        deadline = scraped.payment_deadline_hint
        warnings.append("payment_date_estimated")

    order_month = normalize_month(payload.order_month)
    if not order_month and payload.ordered_date:
        order_month = normalize_month(payload.ordered_date[:7])

    now_iso = datetime.now(UTC).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO items (
                gcode, name, url, image_filename, price_jpy, shipping_jpy,
                release_label, release_date, payment_deadline,
                transit_days_min, transit_days_max, is_active, last_synced,
                ordered_by, order_month, ordered_date, order_number, status, vendor
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(gcode) DO UPDATE SET
                name = CASE WHEN excluded.name != excluded.gcode THEN excluded.name ELSE items.name END,
                url = excluded.url,
                vendor = excluded.vendor,
                image_filename = COALESCE(excluded.image_filename, items.image_filename),
                price_jpy = CASE WHEN excluded.price_jpy > 0 THEN excluded.price_jpy ELSE items.price_jpy END,
                shipping_jpy = excluded.shipping_jpy,
                payment_deadline = COALESCE(excluded.payment_deadline, items.payment_deadline),
                release_label = COALESCE(excluded.release_label, items.release_label),
                release_date = COALESCE(excluded.release_date, items.release_date),
                last_synced = excluded.last_synced
            """,
            (
                scraped.key, scraped.name, scraped.url, scraped.image_filename,
                scraped.price_jpy or 0, payload.shipping_jpy,
                scraped.release_label, scraped.release_date, deadline,
                payload.transit_days_min, payload.transit_days_max, now_iso,
                payload.ordered_by.strip() or settings["default_ordered_by"],
                order_month, payload.ordered_date, payload.order_number.strip(),
                payload.status, scraped.vendor,
            ),
        )
        if scraped.price_jpy:
            record_price(conn, scraped.key, scraped.price_jpy, now_iso)
        conn.commit()

    return {"status": "ok", "key": scraped.key, "vendor": scraped.vendor, "warnings": warnings}


@app.patch("/api/items/{item_id}")
async def update_item(item_id: int, payload: UpdateItemRequest):
    data = payload.model_dump(exclude_unset=True)
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise api_error(404, "not_found", "Item not found")

        release_label, release_date = row["release_label"], row["release_date"]
        if data.get("release_label") is not None:
            parsed_label, parsed_date = parse_release_date(data["release_label"])
            release_label = parsed_label or data["release_label"].strip()
            if parsed_date:
                release_date = parsed_date
        if data.get("release_date") is not None:
            release_date = _valid_day(data["release_date"])

        def pick(field: str):
            return row[field] if data.get(field) is None else data[field]

        deadline = row["payment_deadline"]
        if "payment_deadline" in data:
            deadline = _valid_day(data["payment_deadline"])
        order_month = row["order_month"] if data.get("order_month") is None else normalize_month(data["order_month"])
        is_active = row["is_active"] if data.get("is_active") is None else (1 if data["is_active"] else 0)

        conn.execute(
            """
            UPDATE items
            SET is_active = ?, name = ?, custom_title = ?, price_jpy = ?, shipping_jpy = ?,
                release_label = ?, release_date = ?, payment_deadline = ?,
                transit_days_min = ?, transit_days_max = ?,
                order_number = ?, order_month = ?, ordered_date = ?, ordered_by = ?,
                notes = ?, status = ?
            WHERE id = ?
            """,
            (
                is_active, pick("name"), pick("custom_title"), pick("price_jpy"), pick("shipping_jpy"),
                release_label, release_date, deadline,
                pick("transit_days_min"), pick("transit_days_max"),
                pick("order_number"), order_month, pick("ordered_date"), pick("ordered_by"),
                pick("notes"), pick("status"), item_id,
            ),
        )
        conn.commit()
    return {"status": "ok"}


@app.post("/api/items/{item_id}/sync")
async def sync_item(item_id: int, headless: bool = False):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise api_error(404, "not_found", "Item not found")

    try:
        scraped = await vendors.fetch_item(row["url"], headless=headless)
    except VendorError as exc:
        raise api_error(400, exc.code, exc.message) from None
    except Exception as exc:
        logger.exception("Syncing %s failed", row["url"])
        raise api_error(400, "fetch_failed", f"{type(exc).__name__}: {str(exc).strip() or repr(exc)}") from None

    # Keep what we already have when the page could not be read properly.
    new_price = scraped.price_jpy or row["price_jpy"]
    new_name = scraped.name if scraped.name != row["gcode"] else row["name"]
    now_iso = datetime.now(UTC).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE items
            SET name = ?, image_filename = COALESCE(?, image_filename),
                price_jpy = ?, release_label = COALESCE(?, release_label),
                release_date = COALESCE(?, release_date), last_synced = ?
            WHERE id = ?
            """,
            (new_name, scraped.image_filename, new_price, scraped.release_label,
             scraped.release_date, now_iso, item_id),
        )
        changed = bool(scraped.price_jpy) and record_price(conn, row["gcode"], scraped.price_jpy, now_iso)
        conn.commit()

    return {
        "status": "ok",
        "price_jpy": new_price,
        "price_changed": changed and new_price != row["price_jpy"],
        "previous_price_jpy": row["price_jpy"],
        "warnings": scraped.warnings,
    }


@app.get("/api/items/{item_id}/history")
async def item_history(item_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise api_error(404, "not_found", "Item not found")
        points = [
            {"at": r["recorded_at"], "price_jpy": r["price_jpy"]}
            for r in conn.execute(
                "SELECT price_jpy, recorded_at FROM price_history WHERE gcode = ? ORDER BY recorded_at, id",
                (row["gcode"],),
            )
        ]
    # Merge repeats from older versions into real changes, keeping the first date of each price.
    steps: list[dict] = []
    for point in points:
        if not steps or steps[-1]["price_jpy"] != point["price_jpy"]:
            steps.append(point)
    return {
        "id": item_id,
        "name": (row["custom_title"] or "").strip() or row["name"],
        "current_price_jpy": int(row["price_jpy"]),
        "last_synced": row["last_synced"] or "",
        "points": steps,
    }


@app.delete("/api/items/{item_id}")
async def delete_item(item_id: int):
    with get_connection() as conn:
        row = conn.execute("SELECT gcode FROM items WHERE id = ?", (item_id,)).fetchone()
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        if row:
            conn.execute("DELETE FROM price_history WHERE gcode = ?", (row["gcode"],))
        conn.commit()
    return {"status": "ok"}


# --------------------------------------------------------------------------- exports

@app.get("/api/calendar.ics")
async def calendar_file():
    with get_connection() as conn:
        settings = load_settings(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM items ORDER BY id")]
    snapshot = fx.FxSnapshot({}, None, "fallback")
    items = [enrich_item(r, snapshot, []) for r in rows]
    body = reminders.build_ics(items, settings["reminder_days"])
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="payment-deadlines.ics"'},
    )


@app.get("/api/backup")
async def backup_database():
    if not DB_PATH.exists():
        raise api_error(404, "not_found", "Database file not found")
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_filename = f"amiami_backup_{timestamp}.db"
    backup_path = BACKUPS_DIR / backup_filename
    # SQLite's online backup API gives a consistent snapshot even while the app is running.
    with contextlib.closing(sqlite3.connect(DB_PATH)) as src, contextlib.closing(sqlite3.connect(backup_path)) as dst:
        src.backup(dst)
    return FileResponse(path=backup_path, filename=backup_filename, media_type="application/octet-stream")
