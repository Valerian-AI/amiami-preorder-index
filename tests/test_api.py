from datetime import date, timedelta

import pytest
from conftest import make_result

import database
from vendors import VendorError


def add(client, url="https://www.amiami.com/eng/detail/?gcode=FIGURE-100001", **body):
    return client.post("/api/items", json={"url": url, **body})


def item(client, key="FIGURE-100001"):
    return next(i for i in client.get("/api/state").json()["items"] if i["gcode"] == key)


def test_empty_state_and_defaults(client):
    state = client.get("/api/state").json()
    assert state["items"] == [] and state["monthly_totals"] == [] and state["reminders"] == []
    assert state["settings"]["currencies"] == ["USD", "EUR"] and state["settings"]["language"] == "en"
    assert state["fx"]["source"] == "live" and not state["fx"]["stale"]
    assert state["fx"]["rates"] == {"USD": 0.0066, "EUR": 0.0057}
    assert [v["id"] for v in state["vendors"]] == ["amiami", "goodsmile"]
    assert state["statuses"] == list(database.STATUSES)
    assert client.get("/api/health").json()["app"] == "figure-preorder-indexer"


def test_add_item_and_totals(client, scrape):
    scrape.next = make_result(price=10000, release_label="Dec-2026", release_date="2026-12-01")
    r = add(client, shipping_jpy=1000, ordered_date="2026-12-05", ordered_by="  Sam ", transit_days_min=7, transit_days_max=21)
    assert r.status_code == 200 and r.json() == {"status": "ok", "key": "FIGURE-100001", "vendor": "amiami", "warnings": []}
    i = item(client)
    assert (i["price_jpy"], i["shipping_jpy"], i["subtotal_jpy"]) == (10000, 1000, 11000)
    assert i["converted"] == {"USD": 72.6, "EUR": 62.7}
    assert i["order_month"] == "2026-12" and i["ordered_by"] == "Sam"
    assert i["delivery_start"] == "2026-12-08" and i["delivery_end"] == "2026-12-22"
    assert i["vendor_label"] == "AmiAmi" and i["image_url"] is None and i["status"] == "Pre-Ordered"
    totals = client.get("/api/state").json()["yearly_totals"]
    assert totals["jpy"] == 11000 and totals["converted"]["USD"] == 72.6


def test_blank_ordered_by_uses_the_setting(client, scrape):
    client.put("/api/settings", json={"default_ordered_by": "Alex"})
    scrape.next = make_result()
    add(client)
    assert item(client)["ordered_by"] == "Alex"


def test_unreadable_price_is_never_invented_or_overwritten(client, scrape):
    scrape.next = make_result(key="FIGURE-100002", name="FIGURE-100002", price=None, warnings=["price_not_found"])
    r = add(client, url="https://www.amiami.com/eng/detail/?gcode=FIGURE-100002")
    assert r.json()["warnings"] == ["price_not_found"]
    assert item(client, "FIGURE-100002")["price_jpy"] == 0
    iid = item(client, "FIGURE-100002")["id"]
    assert client.get(f"/api/items/{iid}/history").json()["points"] == []

    scrape.next = make_result(key="FIGURE-100001", price=10000)
    add(client)
    scrape.next = make_result(key="FIGURE-100001", name="FIGURE-100001", price=None)
    add(client)  # same item, page unreadable this time
    assert (item(client)["price_jpy"], item(client)["name"]) == (10000, "Figure A")


def test_good_smile_items_get_an_estimated_payment_date_unless_given(client, scrape):
    when = (date.today() + timedelta(days=60)).replace(day=1)
    hint = (when - timedelta(days=21)).isoformat()
    gsc = make_result(key="GSC-56066", name="Nendoroid X", price=6800, vendor="goodsmile",
                      url="https://www.goodsmile.com/en/product/56066", release_label="Feb-2027",
                      release_date=when.isoformat(), payment_deadline_hint=hint)
    scrape.next = gsc
    r = add(client, url="https://www.goodsmile.com/en/product/56066")
    assert r.json()["vendor"] == "goodsmile" and r.json()["warnings"] == ["payment_date_estimated"]
    assert item(client, "GSC-56066")["payment_deadline"] == hint
    assert item(client, "GSC-56066")["vendor_label"] == "Good Smile Company"

    add(client, url="https://www.goodsmile.com/en/product/56066", payment_deadline="2027-03-01")
    assert item(client, "GSC-56066")["payment_deadline"] == "2027-03-01"


def test_vendor_errors_become_clean_api_errors(client, scrape):
    scrape.error = VendorError("security_check", "AmiAmi showed a security check.")
    r = add(client)
    assert r.status_code == 400 and r.json()["detail"] == {"code": "security_check", "message": "AmiAmi showed a security check."}
    scrape.error = RuntimeError("boom")
    r = add(client)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "fetch_failed" and "boom" in r.json()["detail"]["message"]


def test_unsupported_shop_is_rejected_by_the_real_registry(client):
    r = add(client, url="https://example.com/figure/1")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "unsupported_url"
    assert "Good Smile Company" in r.json()["detail"]["message"]


@pytest.mark.parametrize(
    "body",
    [{"payment_deadline": "31/12/2026"}, {"status": "Lost"}, {"shipping_jpy": -5}, {"url": ""}],
)
def test_bad_input_is_rejected_before_scraping(client, scrape, body):
    scrape.next = make_result()
    assert add(client, **body).status_code == 422
    assert scrape.calls == []


def test_sync_records_price_changes_only(client, scrape):
    scrape.next = make_result(price=10000)
    add(client)
    iid = item(client)["id"]

    scrape.next = make_result(price=10000)
    r = client.post(f"/api/items/{iid}/sync").json()
    assert r["price_changed"] is False
    assert len(client.get(f"/api/items/{iid}/history").json()["points"]) == 1

    scrape.next = make_result(name="Figure A v2", price=9000)
    r = client.post(f"/api/items/{iid}/sync").json()
    assert r["price_changed"] is True and r["previous_price_jpy"] == 10000 and r["price_jpy"] == 9000
    h = client.get(f"/api/items/{iid}/history").json()
    assert [p["price_jpy"] for p in h["points"]] == [10000, 9000] and h["current_price_jpy"] == 9000
    i = item(client)
    assert i["name"] == "Figure A v2"
    assert i["price_change"] == {"first": 10000, "previous": 10000, "latest": 9000, "since_first": -1000, "last_change": -1000, "changes": 1}


def test_failed_sync_keeps_what_we_have(client, scrape):
    scrape.next = make_result(price=10000)
    add(client)
    iid = item(client)["id"]
    scrape.next = make_result(name="FIGURE-100001", price=None, warnings=["price_not_found"])
    r = client.post(f"/api/items/{iid}/sync").json()
    assert r["warnings"] == ["price_not_found"] and r["price_jpy"] == 10000
    assert (item(client)["price_jpy"], item(client)["name"]) == (10000, "Figure A")
    assert len(client.get(f"/api/items/{iid}/history").json()["points"]) == 1


def test_history_merges_repeats_from_older_versions(client, scrape):
    scrape.next = make_result(price=10000)
    add(client)
    iid = item(client)["id"]
    with database.get_connection() as conn:
        for p in (10000, 10000, 9500, 9500, 10000):
            conn.execute("INSERT INTO price_history (gcode, price_jpy, recorded_at) VALUES ('FIGURE-100001', ?, '2999-01-01')", (p,))
        conn.commit()
    pts = client.get(f"/api/items/{iid}/history").json()["points"]
    assert [p["price_jpy"] for p in pts] == [10000, 9500, 10000]


def test_missing_items_are_404(client):
    assert client.get("/api/items/99/history").status_code == 404
    assert client.patch("/api/items/99", json={"notes": "x"}).status_code == 404
    assert client.post("/api/items/99/sync").status_code == 404
    assert client.delete("/api/items/99").status_code == 200  # deleting nothing is harmless


def test_patch_fields(client, scrape):
    scrape.next = make_result()
    add(client)
    iid = item(client)["id"]
    r = client.patch(f"/api/items/{iid}", json={
        "status": "Paid", "custom_title": "My title", "order_month": "December 2026",
        "release_label": "March 2027", "payment_deadline": "2027-01-15", "price_jpy": 9999, "notes": "n",
    })
    assert r.status_code == 200
    i = item(client)
    assert (i["status"], i["is_paid"], i["display_name"], i["order_month"]) == ("Paid", True, "My title", "2026-12")
    assert (i["release_label"], i["release_date"], i["payment_deadline"], i["price_jpy"]) == ("Mar-2027", "2027-03-01", "2027-01-15", 9999)
    client.patch(f"/api/items/{iid}", json={"payment_deadline": ""})
    assert item(client)["payment_deadline"] == ""
    client.patch(f"/api/items/{iid}", json={"is_active": False})
    assert item(client)["is_active"] is False


def test_patch_validation(client, scrape):
    scrape.next = make_result()
    add(client)
    iid = item(client)["id"]
    assert client.patch(f"/api/items/{iid}", json={"payment_deadline": "soon"}).status_code == 422
    assert client.patch(f"/api/items/{iid}", json={"status": "Lost"}).status_code == 422
    assert client.patch(f"/api/items/{iid}", json={"price_jpy": -1}).status_code == 422


def test_delete_removes_the_item_and_its_history(client, scrape):
    scrape.next = make_result()
    add(client)
    iid = item(client)["id"]
    client.delete(f"/api/items/{iid}")
    assert client.get("/api/state").json()["items"] == []
    with database.get_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 0


def test_year_unpaid_and_monthly_totals(client, scrape):
    for key, price, month, status in [
        ("FIGURE-1AA", 10000, "2026-07", "Pre-Ordered"),
        ("FIGURE-2BB", 20000, "2027-01", "Paid"),
        ("FIGURE-3CC", 5000, "", "Pre-Ordered"),
    ]:
        scrape.next = make_result(key=key, name=key, price=price)
        add(client, url=f"https://www.amiami.com/eng/detail/?gcode={key}", order_month=month, status=status)
    s = client.get("/api/state").json()
    assert s["available_years"] == [2026, 2027]
    assert [m["month"] for m in s["monthly_totals"]] == ["2026-07", "2027-01", ""]  # unassigned last
    assert s["yearly_totals"]["jpy"] == 35000 and s["yearly_totals"]["active_count"] == 3
    assert client.get("/api/state?year=2026").json()["yearly_totals"]["jpy"] == 10000
    assert client.get("/api/state?year=2027").json()["yearly_totals"]["jpy"] == 20000
    assert client.get("/api/state?unpaid_only=true").json()["yearly_totals"]["jpy"] == 15000
    client.patch(f"/api/items/{item(client, 'FIGURE-1AA')['id']}", json={"is_active": False})
    assert client.get("/api/state").json()["yearly_totals"]["jpy"] == 25000


def test_reminders(client, scrape):
    today = date.today()
    for key, offset, status in [("FIGURE-1AA", -3, "Pre-Ordered"), ("FIGURE-2BB", 0, "Pre-Ordered"),
                                ("FIGURE-3CC", 5, "Pre-Ordered"), ("FIGURE-4DD", 30, "Pre-Ordered"),
                                ("FIGURE-5EE", 1, "Paid")]:
        scrape.next = make_result(key=key, name=key)
        add(client, url=f"https://www.amiami.com/eng/detail/?gcode={key}", status=status,
            payment_deadline=(today + timedelta(days=offset)).isoformat())
    rem = client.get("/api/state").json()["reminders"]
    assert [(r["name"], r["severity"], r["days_left"]) for r in rem] == [
        ("FIGURE-1AA", "overdue", -3), ("FIGURE-2BB", "today", 0), ("FIGURE-3CC", "soon", 5)]
    client.put("/api/settings", json={"reminder_days": 2})
    assert [r["name"] for r in client.get("/api/state").json()["reminders"]] == ["FIGURE-1AA", "FIGURE-2BB"]
    client.put("/api/settings", json={"reminder_days": 60})
    assert len(client.get("/api/state").json()["reminders"]) == 4


def test_calendar_export(client, scrape):
    scrape.next = make_result()
    add(client, payment_deadline="2027-01-15")
    scrape.next = make_result(key="FIGURE-2BB", name="Paid one")
    add(client, url="https://www.amiami.com/eng/detail/?gcode=FIGURE-2BB", payment_deadline="2027-01-16", status="Paid")
    r = client.get("/api/calendar.ics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    assert "attachment" in r.headers["content-disposition"]
    assert r.text.startswith("BEGIN:VCALENDAR\r\n") and r.text.rstrip().endswith("END:VCALENDAR")
    assert r.text.count("BEGIN:VEVENT") == 1 and "DTSTART;VALUE=DATE:20270115" in r.text
    assert "TRIGGER:-P7D" in r.text and "Paid one" not in r.text


def test_backup_is_a_real_sqlite_file(client):
    r = client.get("/api/backup")
    assert r.status_code == 200 and r.content.startswith(b"SQLite format 3")


def test_settings_roundtrip_and_validation(client, fx_net):
    assert client.get("/api/settings").json()["currencies"] == ["USD", "EUR"]
    r = client.put("/api/settings", json={"currencies": ["mxn", "gbp"], "language": "es", "reminder_days": 3, "notifications": True})
    assert r.status_code == 200 and r.json()["currencies"] == ["MXN", "GBP"] and r.json()["language"] == "es"
    s = client.get("/api/state").json()
    assert s["settings"]["notifications"] is True and set(s["fx"]["rates"]) == {"MXN", "GBP"}
    for bad, code in [
        ({"currencies": ["JPY"]}, "invalid_currencies"), ({"currencies": ["US"]}, "invalid_currencies"),
        ({"currencies": ["USD", "EUR", "GBP", "MXN"]}, "too_many_currencies"),
        ({"language": "fr"}, "invalid_language"), ({"reminder_days": 99}, "invalid_reminder_days"),
        ({"reminder_days": -1}, "invalid_reminder_days"),
    ]:
        r = client.put("/api/settings", json=bad)
        assert r.status_code == 422 and r.json()["detail"]["code"] == code, bad
    assert client.put("/api/settings", json={"currencies": []}).json()["currencies"] == []
    assert client.get("/api/state").json()["fx"]["rates"] == {}


def test_currency_list_endpoint(client):
    codes = [c["code"] for c in client.get("/api/currencies").json()]
    assert "MXN" in codes and "JPY" not in codes


def test_only_this_computer_may_talk_to_the_app(client, scrape):
    assert client.get("/api/state", headers={"Host": "evil.example.com"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "127.0.0.1:8000"}).status_code == 200
    assert client.get("/api/state", headers={"Host": "localhost:8000"}).status_code == 200
    scrape.next = make_result()
    evil = {"Origin": "https://evil.example.com"}
    assert client.post("/api/items", json={"url": "FIGURE-100001"}, headers=evil).status_code == 403
    assert client.delete("/api/items/1", headers=evil).status_code == 403
    assert scrape.calls == []
    sandboxed = {"Origin": "null"}  # how a sandboxed frame on another site identifies itself
    assert client.post("/api/items", json={"url": "FIGURE-100001"}, headers=sandboxed).status_code == 403
    assert client.get("/api/state", headers={"Host": "[::1]:8000"}).status_code == 200
    assert client.get("/api/state", headers={"Host": "[::1]"}).status_code == 200
    assert client.get("/api/state", headers={"Host": "127.0.0.1.evil.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": ""}).status_code == 403
    assert scrape.calls == []
    ok = {"Origin": "http://127.0.0.1:8000", "Host": "127.0.0.1:8000"}
    assert client.post("/api/items", json={"url": "FIGURE-100001"}, headers=ok).status_code == 200
