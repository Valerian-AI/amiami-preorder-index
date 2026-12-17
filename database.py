"""SQLite schema, migrations and user settings."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import date, datetime

from dateutil import parser as date_parser

from config import APP_DIR, DB_PATH, DEFAULT_ORDERED_BY, IMAGES_DIR

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

SUPPORTED_LANGUAGES = ("en", "es")
MAX_EXTRA_CURRENCIES = 3
STATUSES = ("Pre-Ordered", "Invoice Ready", "Paid", "Shipped", "Delivered")
PAID_STATUSES = frozenset({"Paid", "Shipped", "Delivered"})


class SettingsError(ValueError):
    """Raised when a settings value is invalid. The message is a stable error code."""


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


class _Connection(sqlite3.Connection):
    """`with get_connection() as conn:` commits (or rolls back) AND closes the connection.

    The plain sqlite3 connection only commits, which leaves the file open. On Windows an open
    database file cannot be deleted, moved or backed up cleanly.
    """

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, factory=_Connection)
    conn.row_factory = sqlite3.Row
    return conn


# --------------------------------------------------------------------------- settings

def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _default_settings(conn: sqlite3.Connection) -> dict:
    # Installs that already have orders keep the original GBP + MXN view.
    has_items = conn.execute("SELECT 1 FROM items LIMIT 1").fetchone() is not None
    return {
        "language": "en",
        "currencies": ["GBP", "MXN"] if has_items else ["USD", "EUR"],
        "default_ordered_by": DEFAULT_ORDERED_BY,
        "reminder_days": 7,
        "notifications": False,
    }


def validate_settings(patch: dict) -> dict:
    """Validate a (partial) settings dict and return the cleaned version."""
    clean: dict = {}
    if "language" in patch:
        lang = str(patch["language"]).strip().lower()
        if lang not in SUPPORTED_LANGUAGES:
            raise SettingsError("invalid_language")
        clean["language"] = lang
    if "currencies" in patch:
        raw = patch["currencies"]
        if not isinstance(raw, (list, tuple)):
            raise SettingsError("invalid_currencies")
        codes: list[str] = []
        for item in raw:
            code = str(item).strip().upper()
            if not CURRENCY_RE.match(code) or code == "JPY":
                raise SettingsError("invalid_currencies")
            if code not in codes:
                codes.append(code)
        if len(codes) > MAX_EXTRA_CURRENCIES:
            raise SettingsError("too_many_currencies")
        clean["currencies"] = codes
    if "default_ordered_by" in patch:
        clean["default_ordered_by"] = str(patch["default_ordered_by"]).strip()[:40]
    if "reminder_days" in patch:
        try:
            days = int(patch["reminder_days"])
        except (TypeError, ValueError):
            raise SettingsError("invalid_reminder_days") from None
        if not 0 <= days <= 60:
            raise SettingsError("invalid_reminder_days")
        clean["reminder_days"] = days
    if "notifications" in patch:
        clean["notifications"] = bool(patch["notifications"])
    return clean


def load_settings(conn: sqlite3.Connection | None = None) -> dict:
    own = conn is None
    conn = conn or get_connection()
    try:
        merged = _default_settings(conn)
        raw = get_setting(conn, "user_settings")
        if raw:
            try:
                stored = json.loads(raw)
                if isinstance(stored, dict):
                    merged.update(validate_settings({k: v for k, v in stored.items() if k in merged}))
            except (ValueError, SettingsError):
                pass  # a damaged settings row falls back to defaults
        return merged
    finally:
        if own:
            conn.close()


def save_settings(patch: dict) -> dict:
    clean = validate_settings(patch)
    with get_connection() as conn:
        current = load_settings(conn)
        current.update(clean)
        set_setting(conn, "user_settings", json.dumps(current))
        conn.commit()
    return current


# --------------------------------------------------------------------------- schema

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
        conn.execute("CREATE INDEX IF NOT EXISTS idx_price_history_gcode ON price_history (gcode)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )

        # Safely add newer columns to databases created by older versions.
        existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(items)")}
        new_columns = {
            "custom_title": "TEXT",
            "order_number": "TEXT DEFAULT ''",
            "order_month": "TEXT DEFAULT ''",
            "ordered_date": "TEXT DEFAULT ''",
            "ordered_by": "TEXT DEFAULT ''",
            "notes": "TEXT DEFAULT ''",
            "status": "TEXT DEFAULT 'Pre-Ordered'",
            "vendor": "TEXT DEFAULT 'amiami'",
        }
        for col_name, col_def in new_columns.items():
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE items ADD COLUMN {col_name} {col_def}")

        conn.execute("UPDATE items SET vendor = 'amiami' WHERE vendor IS NULL OR vendor = ''")

        # One-time cleanup: turn free-text months ("December 2026") into YYYY-MM.
        rows = conn.execute(
            "SELECT DISTINCT order_month FROM items WHERE order_month IS NOT NULL AND order_month != ''"
        ).fetchall()
        for row in rows:
            old = row["order_month"]
            new = normalize_month(old)
            if new != old:
                conn.execute("UPDATE items SET order_month = ? WHERE order_month = ?", (new, old))

        # Remember the settings an existing install effectively had.
        if get_setting(conn, "user_settings") is None:
            set_setting(conn, "user_settings", json.dumps(_default_settings(conn)))

        conn.commit()

    _migrate_legacy_images()


def _migrate_legacy_images() -> None:
    """Older versions stored images in static/images next to the code. Copy them over."""
    legacy = APP_DIR / "static" / "images"
    if not legacy.is_dir() or legacy.resolve() == IMAGES_DIR.resolve():
        return
    for src in legacy.iterdir():
        if src.is_file() and src.name != ".gitkeep":
            dest = IMAGES_DIR / src.name
            if not dest.exists():
                shutil.copy2(src, dest)
