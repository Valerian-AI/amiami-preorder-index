import re
import sqlite3
from datetime import date, datetime
from pathlib import Path

from dateutil import parser as date_parser

DB_PATH = Path(__file__).parent / "amiami.db"

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def normalize_month(value: str | None) -> str:
    """Return a YYYY-MM string when the text looks like a month, else the trimmed text.

    Keeps the monthly totals sorted correctly and matches <input type="month">.
    """
    text = (value or "").strip()
    if not text or MONTH_RE.match(text):
        return text
    try:
        dt = date_parser.parse(text, default=datetime(date.today().year, 1, 1))
        return dt.strftime("%Y-%m")
    except (ValueError, OverflowError):
        return text


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gcode TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                url TEXT NOT NULL,
                image_filename TEXT,
                price_jpy INTEGER NOT NULL DEFAULT 0,
                shipping_jpy INTEGER NOT NULL DEFAULT 0,
                release_label TEXT,
                release_date TEXT,
                payment_deadline TEXT,
                transit_days_min INTEGER NOT NULL DEFAULT 7,
                transit_days_max INTEGER NOT NULL DEFAULT 21,
                is_active INTEGER NOT NULL DEFAULT 1,
                last_synced TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gcode TEXT NOT NULL,
                price_jpy INTEGER NOT NULL,
                recorded_at TEXT NOT NULL
            )
            """
        )

        # Safely add custom ledger and status columns to existing databases
        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(items)").fetchall()
        }
        new_columns = {
            "custom_title": "TEXT",
            "order_number": "TEXT DEFAULT ''",
            "order_month": "TEXT DEFAULT ''",
            "ordered_date": "TEXT DEFAULT ''",
            "ordered_by": "TEXT DEFAULT ''",
            "notes": "TEXT DEFAULT ''",
            "status": "TEXT DEFAULT 'Pre-Ordered'",
        }
        for col_name, col_def in new_columns.items():
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE items ADD COLUMN {col_name} {col_def}")

        # One-time cleanup: turn free-text months ("December 2026") into YYYY-MM.
        rows = conn.execute(
            "SELECT DISTINCT order_month FROM items WHERE order_month IS NOT NULL AND order_month != ''"
        ).fetchall()
        for row in rows:
            old = row["order_month"]
            new = normalize_month(old)
            if new != old:
                conn.execute(
                    "UPDATE items SET order_month = ? WHERE order_month = ?", (new, old)
                )

        conn.commit()
