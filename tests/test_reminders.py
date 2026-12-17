from datetime import UTC, date, datetime

import reminders as r


def mk(i, name, deadline, paid=False, active=True, total=1000):
    return {"id": i, "display_name": name, "is_active": active, "is_paid": paid, "payment_deadline": deadline, "subtotal_jpy": total}


TODAY = date(2026, 12, 13)


def test_selection_and_order():
    items = [mk(1, "b", "2026-12-20"), mk(2, "paid", "2026-12-14", paid=True), mk(3, "late", "2026-12-01"),
             mk(4, "far", "2027-05-01"), mk(5, "inactive", "2026-12-14", active=False), mk(6, "none", ""), mk(7, "junk", "soon"),
             mk(8, "a", "2026-12-20")]
    got = r.compute_reminders(items, TODAY, 7)
    assert [(x["name"], x["severity"], x["days_left"]) for x in got] == [
        ("late", "overdue", -12), ("a", "soon", 7), ("b", "soon", 7)]
    assert r.compute_reminders(items, TODAY, 0)[0]["name"] == "late" and len(r.compute_reminders(items, TODAY, 0)) == 1
    assert [x["severity"] for x in r.compute_reminders([mk(1, "t", "2026-12-13")], TODAY, 0)] == ["today"]


def test_ics_is_valid_and_escaped():
    now = datetime(2026, 12, 13, tzinfo=UTC)
    ics = r.build_ics([mk(1, "Nendoroid, Test; One\nline", "2026-12-20", total=8900), mk(2, "x", "2026-12-21", paid=True)], 7, now)
    assert ics.count("BEGIN:VEVENT") == ics.count("END:VEVENT") == 1
    assert ics.count("BEGIN:VALARM") == 2 and "TRIGGER:-P7D" in ics and "TRIGGER:PT9H" in ics
    assert "SUMMARY:Payment due: Nendoroid\\, Test\\; One\\nline" in ics
    assert "DTSTAMP:20261213T000000Z" in ics and "UID:payment-1-2026-12-20@figure-preorder-indexer" in ics
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))


def test_zero_lead_days_has_only_the_day_of_alert():
    ics = r.build_ics([mk(1, "x", "2026-12-20")], 0)
    assert ics.count("BEGIN:VALARM") == 1 and "TRIGGER:PT9H" in ics


def test_long_japanese_names_fold_without_breaking_characters():
    ics = r.build_ics([mk(1, "日本語のとても長い名前" * 8, "2026-12-20")], 3)
    unfolded = ics.replace("\r\n ", "")
    assert "日本語のとても長い名前" * 8 in unfolded
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    ics.encode("utf-8").decode("utf-8")


def test_empty_calendar_is_still_valid():
    assert r.build_ics([], 7).startswith("BEGIN:VCALENDAR") and "BEGIN:VEVENT" not in r.build_ics([], 7)
