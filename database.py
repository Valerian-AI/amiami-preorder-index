import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "amiami.db"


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
            "ordered_by": "TEXT DEFAULT 'Summer'",
            "notes": "TEXT DEFAULT ''",
            "status": "TEXT DEFAULT 'Pre-Ordered'",
        }
        for col_name, col_def in new_columns.items():
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE items ADD COLUMN {col_name} {col_def}")

        conn.commit()