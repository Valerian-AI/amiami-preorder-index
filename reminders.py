"""Payment reminders and the calendar (.ics) export."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

PRODID = "-//Figure Pre-Order Indexer//Payments//EN"


def _parse_day(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def compute_reminders(items: list[dict], today: date, lead_days: int) -> list[dict]:
    """Unpaid, active items whose payment deadline is overdue or within `lead_days` days."""
    found: list[dict] = []
    for item in items:
        if not item.get("is_active") or item.get("is_paid"):
            continue
        deadline = _parse_day(item.get("payment_deadline"))
        if deadline is None:
            continue
        days_left = (deadline - today).days
        if days_left > lead_days:
            continue
        severity = "overdue" if days_left < 0 else "today" if days_left == 0 else "soon"
        found.append(
            {
                "id": item["id"],
                "name": item["display_name"],
                "payment_deadline": deadline.isoformat(),
                "days_left": days_left,
                "severity": severity,
                "subtotal_jpy": item.get("subtotal_jpy", 0),
            }
        )
    return sorted(found, key=lambda r: (r["days_left"], r["name"].lower()))


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
        .replace("\r\n", "\\n").replace("\n", "\\n")
    )


def _fold(line: str) -> list[str]:
    """RFC 5545: lines are at most 75 bytes; continuation lines start with a space."""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return [line]
    parts: list[str] = []
    current = b""
    limit = 75
    for ch in line:
        encoded = ch.encode("utf-8")
        if len(current) + len(encoded) > limit:
            parts.append(current.decode("utf-8"))
            current, limit = b"", 74  # the leading space of a continuation line counts too
        current += encoded
    parts.append(current.decode("utf-8"))
    return [parts[0]] + [" " + p for p in parts[1:]]


def build_ics(items: list[dict], lead_days: int, now: datetime | None = None) -> str:
    """One all-day event per unpaid payment deadline, with an alert `lead_days` days before
    and another on the day itself, so the user's calendar app does the reminding."""
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    for item in items:
        if not item.get("is_active") or item.get("is_paid"):
            continue
        deadline = _parse_day(item.get("payment_deadline"))
        if deadline is None:
            continue
        name = item["display_name"]
        amount = f"JPY {int(item.get('subtotal_jpy', 0)):,}"
        summary = f"Payment due: {name}"
        description = f"{name} - {amount}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:payment-{item['id']}-{deadline.isoformat()}@figure-preorder-indexer",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{deadline:%Y%m%d}",
            f"DTEND;VALUE=DATE:{deadline + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(summary)}",
            f"DESCRIPTION:{_escape(description)}",
            "TRANSP:TRANSPARENT",
        ]
        if lead_days > 0:
            lines += [
                "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(summary)}",
                f"TRIGGER:-P{lead_days}D", "END:VALARM",
            ]
        lines += [
            "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(summary)}",
            "TRIGGER:PT9H", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    folded: list[str] = []
    for line in lines:
        folded.extend(_fold(line))
    return "\r\n".join(folded) + "\r\n"
