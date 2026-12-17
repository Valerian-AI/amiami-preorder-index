"""Fake data for screenshots and browser tests. Nothing here is a real order."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

PALETTE = [("#6366f1", "#a78bfa"), ("#f97316", "#fbbf24"), ("#0ea5e9", "#34d399"), ("#ec4899", "#f472b6")]


def make_image(path, label: str, colors: tuple[str, str]) -> None:
    a, b = colors
    path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400" viewBox="0 0 400 400">'
        f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/>'
        f'<stop offset="1" stop-color="{b}"/></linearGradient></defs>'
        f'<rect width="400" height="400" fill="url(#g)"/>'
        f'<circle cx="200" cy="130" r="58" fill="#fff" fill-opacity=".92"/>'
        f'<path d="M110 380c0-86 38-150 90-150s90 64 90 150z" fill="#fff" fill-opacity=".92"/>'
        f'<text x="200" y="392" text-anchor="middle" font-family="sans-serif" font-size="20" fill="#0f172a" '
        f'font-weight="700">{label}</text></svg>',
        encoding="utf-8",
    )


def seed(conn, images_dir) -> None:
    today = date.today()
    day = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
    first_of = lambda n: (today + timedelta(days=n)).replace(day=1)  # noqa: E731
    month = lambda n: first_of(n).strftime("%Y-%m")  # noqa: E731

    items = [
        # key, vendor, name, price, ship, release (days from today), status, deadline (days), order month offset, history
        ("FIGURE-900001", "amiami", "Demo Figure: Starlight Idol 1/7 Scale", 18800, 1500, 110, "Pre-Ordered", 5, -10, [19800, 18800]),
        ("GSC-900002", "goodsmile", "Demo Nendoroid: Moonlit Witch", 6800, 1200, 75, "Pre-Ordered", 24, -10, [6800]),
        ("FIGURE-900003", "amiami", "Demo Figure: Seaside Swimsuit 1/6 Scale", 24500, 2000, -15, "Paid", None, -70, [24500]),
        ("GSC-900004", "goodsmile", "Demo figma: Armored Knight", 9500, 1000, 40, "Invoice Ready", -2, -40, [8800, 9500]),
        ("FIGURE-900005", "amiami", "Demo Scale Figure: Crimson Racer 1/7", 15800, 1800, 190, "Pre-Ordered", None, 0, [15800]),
        ("GSC-900006", "goodsmile", "Demo Nendoroid: Little Dragon Maid", 5900, 900, 130, "Pre-Ordered", 60, 0, [5900]),
    ]
    for idx, (key, vendor, name, price, ship, rel, status, deadline, month_off, history) in reversed(list(enumerate(items))):
        image = f"{key}.svg"
        make_image(images_dir / image, "DEMO", PALETTE[idx % len(PALETTE)])
        release = first_of(rel)
        conn.execute(
            """INSERT INTO items (gcode, name, url, image_filename, price_jpy, shipping_jpy, release_label, release_date,
               payment_deadline, transit_days_min, transit_days_max, is_active, last_synced, order_number, order_month,
               ordered_date, ordered_by, notes, status, vendor)
               VALUES (?,?,?,?,?,?,?,?,?,7,21,1,?,?,?,?,?,?,?,?)""",
            (
                key, name,
                f"https://www.amiami.com/eng/detail/?gcode={key}" if vendor == "amiami" else f"https://www.goodsmile.com/en/product/{key[4:]}",
                image, price, ship, release.strftime("%b-%Y"), release.isoformat(),
                day(deadline) if deadline is not None else None,
                datetime.now(UTC).isoformat(),
                f"2409{18200 + idx}" if status != "Pre-Ordered" else "", month(month_off), day(-20),
                "Me", "Combined shipping" if idx == 0 else "", status, vendor,
            ),
        )
        for step, p in enumerate(history):
            when = (datetime.now(UTC) - timedelta(days=30 * (len(history) - step))).isoformat()
            conn.execute("INSERT INTO price_history (gcode, price_jpy, recorded_at) VALUES (?,?,?)", (key, p, when))
    conn.commit()
