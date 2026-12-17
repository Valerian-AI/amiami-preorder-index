import sqlite3
from pathlib import Path

import pytest
from conftest import run  # noqa: F401

import config
import database

# Exactly what the previous version (v1.x, the one on GitHub before this release) created.
LEGACY_SCHEMA = """
CREATE TABLE items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, gcode TEXT UNIQUE NOT NULL, name TEXT NOT NULL, url TEXT NOT NULL,
    image_filename TEXT, price_jpy INTEGER NOT NULL DEFAULT 0, shipping_jpy INTEGER NOT NULL DEFAULT 0,
    release_label TEXT, release_date TEXT, payment_deadline TEXT,
    transit_days_min INTEGER NOT NULL DEFAULT 7, transit_days_max INTEGER NOT NULL DEFAULT 21,
    is_active INTEGER NOT NULL DEFAULT 1, last_synced TEXT,
    custom_title TEXT, order_number TEXT DEFAULT '', order_month TEXT DEFAULT '', ordered_date TEXT DEFAULT '',
    ordered_by TEXT DEFAULT 'Summer', notes TEXT DEFAULT '', status TEXT DEFAULT 'Pre-Ordered');
CREATE TABLE price_history (id INTEGER PRIMARY KEY AUTOINCREMENT, gcode TEXT NOT NULL, price_jpy INTEGER NOT NULL, recorded_at TEXT NOT NULL);
"""


def _legacy_db(with_items=True, minimal=False):
    for suffix in ("", "-journal"):
        Path(str(config.DB_PATH) + suffix).unlink(missing_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    schema = LEGACY_SCHEMA
    if minimal:  # the very first release had no ledger columns
        schema = schema.replace(",\n    custom_title TEXT, order_number TEXT DEFAULT '', order_month TEXT DEFAULT '', ordered_date TEXT DEFAULT '',\n    ordered_by TEXT DEFAULT 'Summer', notes TEXT DEFAULT '', status TEXT DEFAULT 'Pre-Ordered'", "")
    conn.executescript(schema)
    if with_items:
        conn.execute("INSERT INTO items (gcode,name,url,price_jpy,shipping_jpy,release_label,release_date) VALUES ('FIGURE-111111','Old Figure','https://www.amiami.com/eng/detail/?gcode=FIGURE-111111',8000,900,'Jul-2026','2026-07-01')")
        if not minimal:
            conn.execute("UPDATE items SET order_month='July 2026', ordered_by='Summer', status='Paid'")
        conn.executemany("INSERT INTO price_history (gcode, price_jpy, recorded_at) VALUES ('FIGURE-111111', ?, '2026-07-01')", [(8000,), (8000,)])
    conn.commit()
    conn.close()


def test_upgrade_keeps_orders_and_the_old_currency_view():
    _legacy_db()
    database.init_db()
    with database.get_connection() as conn:
        row = conn.execute("SELECT * FROM items").fetchone()
        assert (row["name"], row["price_jpy"], row["shipping_jpy"], row["status"], row["ordered_by"]) == ("Old Figure", 8000, 900, "Paid", "Summer")
        assert row["vendor"] == "amiami" and row["order_month"] == "2026-07"
        assert conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 2
        assert database.load_settings(conn)["currencies"] == ["GBP", "MXN"]  # what they had before


def test_upgrade_from_the_very_first_release():
    _legacy_db(minimal=True)
    database.init_db()
    with database.get_connection() as conn:
        row = conn.execute("SELECT * FROM items").fetchone()
        assert row["status"] == "Pre-Ordered" and row["vendor"] == "amiami" and row["order_month"] == ""


def test_empty_legacy_db_gets_the_new_defaults():
    _legacy_db(with_items=False)
    database.init_db()
    assert database.load_settings()["currencies"] == ["USD", "EUR"]


def test_init_is_idempotent_and_keeps_user_settings():
    database.init_db()
    database.save_settings({"currencies": ["CAD"], "language": "es"})
    database.init_db()
    database.init_db()
    s = database.load_settings()
    assert s["currencies"] == ["CAD"] and s["language"] == "es"


def test_a_damaged_settings_row_falls_back_to_defaults():
    database.init_db()
    with database.get_connection() as conn:
        database.set_setting(conn, "user_settings", "{not json")
        conn.commit()
    assert database.load_settings()["language"] == "en"
    with database.get_connection() as conn:
        database.set_setting(conn, "user_settings", '{"currencies": ["JPY", "??"], "language": "xx", "reminder_days": 7}')
        conn.commit()
    s = database.load_settings()
    assert s["language"] == "en" and s["currencies"] == ["USD", "EUR"] and s["reminder_days"] == 7


def test_legacy_images_are_copied_to_the_new_folder(tmp_path, monkeypatch):
    legacy = tmp_path / "static" / "images"
    legacy.mkdir(parents=True)
    (legacy / "FIGURE-1.jpg").write_bytes(b"img")
    (legacy / ".gitkeep").write_text("")
    monkeypatch.setattr(database, "APP_DIR", tmp_path)
    database.init_db()
    assert (config.IMAGES_DIR / "FIGURE-1.jpg").read_bytes() == b"img"
    assert not (config.IMAGES_DIR / ".gitkeep").exists()


@pytest.mark.parametrize("raw,expected", [
    ("2026-12", "2026-12"), ("December 2026", "2026-12"), ("Dec 2026", "2026-12"), ("12/2026", "2026-12"),
    ("2026-12-05", "2026-12"), ("", ""), (None, ""), ("Unassigned Month", "Unassigned Month"),
])
def test_normalize_month(raw, expected):
    assert database.normalize_month(raw) == expected


def test_connections_are_closed_after_use():
    import sqlite3

    database.init_db()
    with database.get_connection() as conn:
        conn.execute("SELECT 1")
    with pytest.raises(sqlite3.ProgrammingError):  # "Cannot operate on a closed database"
        conn.execute("SELECT 1")
    config.DB_PATH.rename(config.DB_PATH.with_suffix(".moved"))  # what Windows refuses if a handle is open
    config.DB_PATH.with_suffix(".moved").rename(config.DB_PATH)


def test_a_failed_transaction_is_rolled_back_and_closed():
    import sqlite3

    database.init_db()
    with pytest.raises(RuntimeError):
        with database.get_connection() as conn:
            conn.execute("INSERT INTO settings (key, value) VALUES ('x', 'y')")
            raise RuntimeError("boom")
    with database.get_connection() as conn:
        assert database.get_setting(conn, "x") is None
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
