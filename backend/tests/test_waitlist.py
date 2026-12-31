"""Waiting list: freed slots go to the first person waiting."""
from datetime import timedelta

from app.models import BookingStatus, SlotBooking, WaitlistEntry
from app.services import bookings as svc
from app.services import notify
from app.services.timeutil import utcnow

from .test_office_parking import book, employee, iso, office, tomorrow_at  # noqa: F401


def body(office, vid, start=None, end=None, **kw):
    return {"office_id": office["id"], "vehicle_id": vid, "start_at": iso(start or tomorrow_at(9)),
            "end_at": iso(end or tomorrow_at(18)), **kw}


def fill(client, db, office):
    """Three employees take the three car slots."""
    out = []
    for i in range(3):
        h, v = employee(client, db, f"user{i}", f"KA01AA100{i}")
        out.append((h, book(client, h, office["id"], v).json()))
    return out


def test_first_waiting_gets_the_cancelled_slot(client, db, office, monkeypatch):  # noqa: F811
    mails = []
    monkeypatch.setattr(notify, "send_user_email", lambda to, s, b: mails.append((to, s)))
    taken = fill(client, db, office)
    h1, v1 = employee(client, db, "first", "KA05AA0001")
    h2, v2 = employee(client, db, "second", "KA05AA0002")
    r = client.post("/api/waitlist", headers=h1, json=body(office, v1))
    assert r.status_code == 201 and r.json()["position"] == 1, r.text
    assert client.post("/api/waitlist", headers=h2, json=body(office, v2)).json()["position"] == 2
    assert client.post("/api/waitlist", headers=h1, json=body(office, v1)).status_code == 409  # twice

    h, b = taken[1]
    r = client.post(f"/api/bookings/{b['id']}/cancel", headers=h, json={})
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    mine = client.get("/api/me/bookings", headers=h1).json()["items"]
    assert [x["slot_code"] for x in mine] == [b["slot_code"]]
    assert client.get("/api/me/waitlist", headers=h1).json() == []
    assert client.get("/api/me/waitlist", headers=h2).json()[0]["position"] == 1
    assert mails == [("first@corp.com", f"Parking slot {b['slot_code']} is yours")]


def test_only_when_full_and_only_own_entries(client, db, office):  # noqa: F811
    h, v = employee(client, db, "asha", "KA05AA0001")
    r = client.post("/api/waitlist", headers=h, json=body(office, v))
    assert r.status_code == 409 and "book it" in r.text
    fill(client, db, office)
    w = client.post("/api/waitlist", headers=h, json=body(office, v)).json()
    h2, v2 = employee(client, db, "ravi", "KA05AA0002")
    assert client.delete(f"/api/waitlist/{w['id']}", headers=h2).status_code == 404
    assert client.post("/api/waitlist", headers=h2, json=body(office, v)).status_code == 400  # someone else's vehicle
    assert client.delete(f"/api/waitlist/{w['id']}", headers=h).json()["status"] == "CANCELLED"
    assert client.delete(f"/api/waitlist/{w['id']}", headers=h).status_code == 409


def test_next_person_is_served_if_the_first_does_not_fit(client, db, office):  # noqa: F811
    taken = fill(client, db, office)
    h1, v1 = employee(client, db, "first", "KA05AA0001")
    h2, v2 = employee(client, db, "second", "KA05AA0002")
    client.post("/api/waitlist", headers=h1, json=body(office, v1, tomorrow_at(8), tomorrow_at(12)))
    client.post("/api/waitlist", headers=h2, json=body(office, v2, tomorrow_at(15), tomorrow_at(17)))
    h, b = taken[0]
    r = client.put(f"/api/bookings/{b['id']}", headers=h, json={"start_at": iso(tomorrow_at(9)), "end_at": iso(tomorrow_at(14))})
    assert r.status_code == 200, r.text
    assert client.get("/api/me/bookings", headers=h1).json()["total"] == 0
    assert client.get("/api/me/bookings", headers=h2).json()["total"] == 1


def test_no_show_slot_is_given_from_now_and_late_entries_expire(client, db, office):  # noqa: F811
    taken = fill(client, db, office)
    h1, v1 = employee(client, db, "first", "KA05AA0001")
    client.post("/api/waitlist", headers=h1, json=body(office, v1))
    # move everything to today: the bookings started 40 minutes ago, nobody checked in to the first one
    db.query(type(db.get(svc.Office, office["id"]))).update({"is_24h": True})
    now = utcnow()
    start, end = now - timedelta(minutes=40), now + timedelta(hours=3)
    db.query(SlotBooking).update({"start_at": start, "end_at": end, "status": BookingStatus.CHECKED_IN})
    db.get(SlotBooking, taken[0][1]["id"]).status = BookingStatus.CONFIRMED
    db.query(WaitlistEntry).update({"start_at": start, "end_at": end})
    db.commit()
    res = svc.sweep(db)
    assert res["released"] == 1 and res["waitlist_assigned"] == 1
    b = client.get("/api/me/bookings", headers=h1).json()["items"][0]
    assert b["status"] == "CONFIRMED"
    mine = db.get(SlotBooking, b["id"])
    assert abs((mine.start_at - utcnow()).total_seconds()) < 60
    assert svc.sweep(db)["released"] == 0  # the new person has the full check-in time

    h2, v2 = employee(client, db, "late", "KA05AA0002")
    r = client.post("/api/waitlist", headers=h2, json=body(office, v2, now, now + timedelta(hours=2)))
    assert r.status_code == 201, r.text
    db.query(WaitlistEntry).filter_by(id=r.json()["id"]).update({"end_at": utcnow() + timedelta(minutes=10)})
    db.commit()
    svc.sweep(db)
    db.expire_all()
    assert db.get(WaitlistEntry, r.json()["id"]).status == "EXPIRED"
