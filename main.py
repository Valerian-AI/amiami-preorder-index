import asyncio
import sqlite3
import sys

if sys.platform.startswith("win"):
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import httpx
from pydantic import BaseModel

from database import DB_PATH, get_connection, init_db
from scraper import fetch_amiami_item, parse_release_date

BASE_DIR = Path(__file__).parent
BACKUPS_DIR = BASE_DIR / "backups"
BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AmiAmi Pre-Order Tracker")

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

FX_CACHE: dict = {
    "fetched_at": None,
    "jpy_to_gbp": 0.00476,
    "gbp_to_mxn": 25.5,
    "jpy_to_mxn": 0.121,
}

PAID_STATUSES = {"Paid", "Shipped", "Delivered"}


class AddItemRequest(BaseModel):
    url: str
    shipping_jpy: int = 0
    payment_deadline: Optional[str] = None
    transit_days_min: int = 7
    transit_days_max: int = 21
    ordered_by: str = "Summer"
    order_month: str = ""
    ordered_date: str = ""
    order_number: str = ""
    status: str = "Pre-Ordered"
    headless: bool = False


class UpdateItemRequest(BaseModel):
    is_active: Optional[bool] = None
    name: Optional[str] = None
    custom_title: Optional[str] = None
    price_jpy: Optional[int] = None
    shipping_jpy: Optional[int] = None
    release_label: Optional[str] = None
    release_date: Optional[str] = None
    payment_deadline: Optional[str] = None
    transit_days_min: Optional[int] = None
    transit_days_max: Optional[int] = None
    order_number: Optional[str] = None
    order_month: Optional[str] = None
    ordered_date: Optional[str] = None
    ordered_by: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None


async def get_fx_rates(force_refresh: bool = False) -> dict:
    now = datetime.now(timezone.utc)
    if (
        not force_refresh
        and FX_CACHE["fetched_at"] is not None
        and (now - FX_CACHE["fetched_at"]) < timedelta(hours=6)
    ):
        return FX_CACHE

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r1 = await client.get(
                "https://api.frankfurter.app/latest",
                params={"from": "JPY", "to": "GBP,MXN"},
            )
            r2 = await client.get(
                "https://api.frankfurter.app/latest",
                params={"from": "GBP", "to": "MXN"},
            )
            if r1.status_code == 200 and r2.status_code == 200:
                d1 = r1.json().get("rates", {})
                d2 = r2.json().get("rates", {})
                jpy_gbp = float(d1.get("GBP", FX_CACHE["jpy_to_gbp"]))
                gbp_mxn = float(d2.get("MXN", FX_CACHE["gbp_to_mxn"]))
                chained_jpy_mxn = jpy_gbp * gbp_mxn
                FX_CACHE.update(
                    {
                        "fetched_at": now,
                        "jpy_to_gbp": jpy_gbp,
                        "gbp_to_mxn": gbp_mxn,
                        "jpy_to_mxn": chained_jpy_mxn,
                    }
                )
    except Exception:
        pass

    return FX_CACHE


def convert_jpy(amount_jpy: float, fx: dict) -> dict:
    gbp = round(amount_jpy * fx["jpy_to_gbp"], 2)
    mxn = round(gbp * fx["gbp_to_mxn"], 2)
    return {
        "jpy": round(amount_jpy),
        "gbp": gbp,
        "mxn": mxn,
    }


def enrich_item(row: dict, fx: dict) -> dict:
    today = date.today()
    subtotal_jpy = int(row["price_jpy"]) + int(row["shipping_jpy"])
    converted = convert_jpy(subtotal_jpy, fx)

    days_to_release = None
    if row["release_date"]:
        try:
            rel_dt = date.fromisoformat(row["release_date"])
            days_to_release = (rel_dt - today).days
        except ValueError:
            pass

    days_to_payment = None
    if row["payment_deadline"]:
        try:
            pay_dt = date.fromisoformat(row["payment_deadline"])
            days_to_payment = (pay_dt - today).days
        except ValueError:
            pass

    delivery_window = "Release date TBD"
    if row["release_date"]:
        try:
            rel_dt = date.fromisoformat(row["release_date"])
            est_start = rel_dt + timedelta(days=int(row["transit_days_min"]))
            est_end = rel_dt + timedelta(days=int(row["transit_days_max"]))
            delivery_window = f"{est_start.strftime('%b %d, %Y')} – {est_end.strftime('%b %d, %Y')}"
        except ValueError:
            pass

    display_name = (row.get("custom_title") or "").strip() or row["name"]
    clean_order_month = (row.get("order_month") or "").strip() or "Unassigned Month"
    status = (row.get("status") or "").strip() or "Pre-Ordered"

    return {
        **row,
        "display_name": display_name,
        "custom_title": row.get("custom_title") or "",
        "order_number": row.get("order_number") or "",
        "order_month": row.get("order_month") or "",
        "clean_order_month": clean_order_month,
        "ordered_date": row.get("ordered_date") or "",
        "ordered_by": row.get("ordered_by") or "Summer",
        "notes": row.get("notes") or "",
        "status": status,
        "is_paid": status in PAID_STATUSES,
        "is_active": bool(row["is_active"]),
        "subtotal_jpy": subtotal_jpy,
        "price_gbp": converted["gbp"],
        "price_mxn": converted["mxn"],
        "days_to_release": days_to_release,
        "days_to_payment": days_to_payment,
        "delivery_window": delivery_window,
    }


@app.on_event("startup")
async def startup_event() -> None:
    init_db()
    await get_fx_rates(force_refresh=True)


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")


@app.get("/api/state")
async def get_state(refresh_fx: bool = False, unpaid_only: bool = False):
    fx = await get_fx_rates(force_refresh=refresh_fx)
    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()]

    items = [enrich_item(r, fx) for r in rows]
    counted_items = [
        i for i in items
        if i["is_active"] and (not unpaid_only or not i["is_paid"])
    ]

    month_buckets: dict[str, dict] = {}
    for item in counted_items:
        m_key = item["clean_order_month"]
        if m_key not in month_buckets:
            month_buckets[m_key] = {
                "month": m_key,
                "item_count": 0,
                "jpy": 0,
            }
        month_buckets[m_key]["item_count"] += 1
        month_buckets[m_key]["jpy"] += item["subtotal_jpy"]

    monthly_totals = []
    for m_key in sorted(month_buckets.keys()):
        bucket = month_buckets[m_key]
        conv = convert_jpy(bucket["jpy"], fx)
        monthly_totals.append(
            {
                "month": bucket["month"],
                "item_count": bucket["item_count"],
                "jpy": conv["jpy"],
                "gbp": conv["gbp"],
                "mxn": conv["mxn"],
            }
        )

    yearly_jpy = sum(i["subtotal_jpy"] for i in counted_items)
    yearly_conv = convert_jpy(yearly_jpy, fx)

    return {
        "fx": {
            "jpy_to_gbp": fx["jpy_to_gbp"],
            "gbp_to_mxn": fx["gbp_to_mxn"],
            "jpy_to_mxn": round(fx["jpy_to_mxn"], 4),
            "fetched_at": fx["fetched_at"].isoformat() if fx["fetched_at"] else None,
        },
        "monthly_totals": monthly_totals,
        "yearly_totals": {
            "active_count": len(counted_items),
            "total_count": len(items),
            "jpy": yearly_conv["jpy"],
            "gbp": yearly_conv["gbp"],
            "mxn": yearly_conv["mxn"],
        },
        "items": items,
    }


@app.get("/api/backup")
async def backup_database():
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="Database file not found")

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    backup_filename = f"amiami_backup_{timestamp}.db"
    backup_path = BACKUPS_DIR / backup_filename

    # Use SQLite's native online backup API so the snapshot is 100% consistent
    with sqlite3.connect(DB_PATH) as src_conn, sqlite3.connect(backup_path) as dst_conn:
        src_conn.backup(dst_conn)

    return FileResponse(
        path=backup_path,
        filename=backup_filename,
        media_type="application/octet-stream",
    )


@app.post("/api/items")
async def add_item(payload: AddItemRequest):
    try:
        scraped = await fetch_amiami_item(payload.url, headless=payload.headless)
    except Exception as exc:
        msg = str(exc).strip() or repr(exc)
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {msg}")

    default_order_month = payload.order_month.strip()
    if not default_order_month and payload.ordered_date:
        default_order_month = payload.ordered_date[:7]

    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO items (
                gcode, name, url, image_filename, price_jpy, shipping_jpy,
                release_label, release_date, payment_deadline,
                transit_days_min, transit_days_max, is_active, last_synced,
                ordered_by, order_month, ordered_date, order_number, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(gcode) DO UPDATE SET
                name = excluded.name,
                url = excluded.url,
                image_filename = COALESCE(excluded.image_filename, items.image_filename),
                price_jpy = excluded.price_jpy,
                shipping_jpy = excluded.shipping_jpy,
                payment_deadline = COALESCE(excluded.payment_deadline, items.payment_deadline),
                release_label = COALESCE(excluded.release_label, items.release_label),
                release_date = COALESCE(excluded.release_date, items.release_date),
                last_synced = excluded.last_synced
            """,
            (
                scraped["gcode"],
                scraped["name"],
                scraped["url"],
                scraped["image_filename"],
                scraped["price_jpy"],
                payload.shipping_jpy,
                scraped["release_label"],
                scraped["release_date"],
                payload.payment_deadline,
                payload.transit_days_min,
                payload.transit_days_max,
                now_iso,
                payload.ordered_by.strip() or "Summer",
                default_order_month,
                payload.ordered_date,
                payload.order_number.strip(),
                payload.status.strip() or "Pre-Ordered",
            ),
        )
        conn.execute(
            "INSERT INTO price_history (gcode, price_jpy, recorded_at) VALUES (?, ?, ?)",
            (scraped["gcode"], scraped["price_jpy"], now_iso),
        )
        conn.commit()

    return {"status": "ok", "gcode": scraped["gcode"]}


@app.patch("/api/items/{item_id}")
async def update_item(item_id: int, payload: UpdateItemRequest):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Item not found")

        new_rel_label = row["release_label"]
        new_rel_date = row["release_date"]
        if payload.release_label is not None:
            parsed_label, parsed_date = parse_release_date(payload.release_label)
            new_rel_label = parsed_label or payload.release_label.strip()
            if parsed_date:
                new_rel_date = parsed_date
        if payload.release_date is not None:
            new_rel_date = payload.release_date or None

        new_active = row["is_active"] if payload.is_active is None else (1 if payload.is_active else 0)
        new_name = row["name"] if payload.name is None else payload.name
        new_custom_title = row["custom_title"] if payload.custom_title is None else payload.custom_title
        new_price = row["price_jpy"] if payload.price_jpy is None else payload.price_jpy
        new_shipping = row["shipping_jpy"] if payload.shipping_jpy is None else payload.shipping_jpy
        new_deadline = payload.payment_deadline if payload.payment_deadline is not None else row["payment_deadline"]
        new_min = row["transit_days_min"] if payload.transit_days_min is None else payload.transit_days_min
        new_max = row["transit_days_max"] if payload.transit_days_max is None else payload.transit_days_max
        new_order_num = row["order_number"] if payload.order_number is None else payload.order_number
        new_order_month = row["order_month"] if payload.order_month is None else payload.order_month
        new_ordered_date = row["ordered_date"] if payload.ordered_date is None else payload.ordered_date
        new_ordered_by = row["ordered_by"] if payload.ordered_by is None else payload.ordered_by
        new_notes = row["notes"] if payload.notes is None else payload.notes
        new_status = row["status"] if payload.status is None else payload.status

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
                new_active,
                new_name,
                new_custom_title,
                new_price,
                new_shipping,
                new_rel_label,
                new_rel_date,
                new_deadline,
                new_min,
                new_max,
                new_order_num,
                new_order_month,
                new_ordered_date,
                new_ordered_by,
                new_notes,
                new_status,
                item_id,
            ),
        )
        conn.commit()

    return {"status": "ok"}


@app.post("/api/items/{item_id}/sync")
async def sync_item(item_id: int, headless: bool = False):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Item not found")

    try:
        scraped = await fetch_amiami_item(row["url"], headless=headless)
    except Exception as exc:
        msg = str(exc).strip() or repr(exc)
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {msg}")

    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE items
            SET name = ?, image_filename = COALESCE(?, image_filename),
                price_jpy = ?, release_label = COALESCE(?, release_label),
                release_date = COALESCE(?, release_date), last_synced = ?
            WHERE id = ?
            """,
            (
                scraped["name"],
                scraped["image_filename"],
                scraped["price_jpy"],
                scraped["release_label"],
                scraped["release_date"],
                now_iso,
                item_id,
            ),
        )
        conn.execute(
            "INSERT INTO price_history (gcode, price_jpy, recorded_at) VALUES (?, ?, ?)",
            (row["gcode"], scraped["price_jpy"], now_iso),
        )
        conn.commit()

    return {"status": "ok", "price_jpy": scraped["price_jpy"]}


@app.delete("/api/items/{item_id}")
async def delete_item(item_id: int):
    with get_connection() as conn:
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.commit()
    return {"status": "ok"}