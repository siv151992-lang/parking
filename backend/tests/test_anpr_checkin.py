"""Plate cameras at an office's gate check bookings in and out automatically."""
from datetime import timedelta

import pytest

from app.models import Alert, BookingStatus, Camera, SlotBooking, User
from app.security import hash_password
from app.services import settings_store
from app.services.counting import DetectionEvent, process_detection
from app.services.timeutil import utcnow

from .conftest import login

PW = "Employee-pw1"


@pytest.fixture
def site(client, db):
    """A 24h office with 4 car slots, an entry and an exit camera linked to it, and two employees with bookings now."""
    h = login(client)
    o = client.post("/api/offices", headers=h, json={"name": "Gate Office", "is_24h": True}).json()
    o = client.post(f"/api/offices/{o['id']}/floors", headers=h, json={"name": "G"}).json()
    o = client.post(f"/api/floors/{o['floors'][0]['id']}/zones", headers=h, json={"name": "A"}).json()
    client.post(f"/api/zones/{o['floors'][0]['zones'][0]['id']}/slots", headers=h, json={"prefix": "A", "count": 4})
    cams = {}
    for d in ("ENTRY", "EXIT"):
        r = client.post("/api/cameras", headers=h, json={"name": f"Gate {d}", "direction": d, "is_simulated": True,
                                                         "is_enabled": False, "office_id": o["id"]})
        assert r.status_code == 201, r.text
        assert r.json()["office_id"] == o["id"]
        cams[d] = r.json()["id"]
    people = {}
    for name, plate in (("asha", "MH12AB1234"), ("ravi", "KA05CD5678")):
        db.add(User(username=name, email=f"{name}@corp.com", role="EMPLOYEE", hashed_password=hash_password(PW)))
        db.commit()
        hu = login(client, name, PW)
        vid = client.post("/api/me/vehicles", headers=hu, json={"plate_number": plate}).json()["id"]
        start = utcnow() + timedelta(minutes=10)
        b = client.post("/api/bookings", headers=hu, json={"office_id": o["id"], "vehicle_id": vid,
                                                          "start_at": start.isoformat(), "end_at": (start + timedelta(hours=8)).isoformat()})
        assert b.status_code == 201, b.text
        people[name] = b.json()
    return {"office": o["id"], "cams": cams, "people": people, "admin": h}


def read(db, camera_id, plate, conf=0.95, sim=False, t=None):
    return process_detection(db, camera_id, DetectionEvent(plate_text=plate, plate_confidence=conf, timestamp=t or utcnow(),
                                                           is_simulated=sim))


def booking(db, bid):
    db.expire_all()
    return db.get(SlotBooking, bid)


def test_entry_checks_in_and_exit_checks_out(db, site):
    asha = site["people"]["asha"]
    r = read(db, site["cams"]["ENTRY"], "MH12AB1234")
    assert r["booking"]["action"] == "CHECK_IN" and r["booking"]["code"] == asha["code"]
    b = booking(db, asha["id"])
    assert b.status == BookingStatus.CHECKED_IN and b.checkin_method == "ANPR"
    assert b.checkin_camera_id == site["cams"]["ENTRY"] and b.handled_by_id is None
    # the facility count works as before, alongside
    assert r["status"] == "ENTRY_CREATED"
    # a second read at the gate does not do it twice
    r = read(db, site["cams"]["ENTRY"], "MH12AB1234", t=utcnow() + timedelta(minutes=5))
    assert r.get("booking", {}).get("action") in (None, "ALREADY_PARKED")
    r = read(db, site["cams"]["EXIT"], "MH12AB1234", t=utcnow() + timedelta(hours=3))
    assert r["booking"]["action"] == "CHECK_OUT"
    b = booking(db, asha["id"])
    assert b.status == BookingStatus.COMPLETED and b.checkout_method == "ANPR"
    # ravi's booking is untouched
    assert booking(db, site["people"]["ravi"]["id"]).status == BookingStatus.CONFIRMED


def test_ocr_error_still_matches_unless_ambiguous(db, site):
    r = read(db, site["cams"]["ENTRY"], "MH12A81234")          # B read as 8
    assert r["booking"]["action"] == "CHECK_IN" and r["booking"]["fuzzy"] is True
    assert booking(db, site["people"]["asha"]["id"]).status == BookingStatus.CHECKED_IN
    # a read that is one character from two different booked plates is not used
    s = utcnow() + timedelta(minutes=5)
    for i, plate in enumerate(("TN01AA1111", "TN01AA1112")):
        db.add(SlotBooking(code=f"AMB0000{i}", qr_token="t", user_id=1, office_id=site["office"], slot_id=None,
                           slot_code="X", plate_number=plate, start_at=s, end_at=s + timedelta(hours=2), status="CONFIRMED"))
    db.commit()
    r = read(db, site["cams"]["ENTRY"], "TN01AA1113", t=utcnow() + timedelta(seconds=90))
    assert r["booking"]["action"] == "NO_BOOKING"


def test_not_due_yet_and_settings(db, site):
    # 3 hours before the start (check-in opens 60 minutes before): not checked in
    r = read(db, site["cams"]["ENTRY"], "MH12AB1234", t=utcnow() - timedelta(hours=3))
    assert r["booking"]["action"] == "NO_BOOKING"
    settings_store.update(db, {"anpr_booking_checkin": False}); db.commit(); settings_store.invalidate()
    r = read(db, site["cams"]["ENTRY"], "KA05CD5678")
    assert "booking" not in r and booking(db, site["people"]["ravi"]["id"]).status == BookingStatus.CONFIRMED


def test_simulated_camera_is_labelled(db, site):
    read(db, site["cams"]["ENTRY"], "KA05CD5678", sim=True)
    b = booking(db, site["people"]["ravi"]["id"])
    assert b.status == BookingStatus.CHECKED_IN and b.checkin_method == "ANPR_SIM"


def test_unbooked_vehicle_alert(db, site):
    read(db, site["cams"]["ENTRY"], "DL01ZZ9999")
    assert db.query(Alert).filter(Alert.title.like("Vehicle without a booking%")).count() == 0   # off by default
    settings_store.update(db, {"anpr_alert_unbooked": True}); db.commit(); settings_store.invalidate()
    read(db, site["cams"]["ENTRY"], "DL02ZZ8888")
    read(db, site["cams"]["ENTRY"], "DL03ZZ7777", sim=True)                                       # never for simulated
    assert [a.plate_number for a in db.query(Alert).filter(Alert.title.like("Vehicle without a booking%"))] == ["DL02ZZ8888"]


def test_cameras_without_office_do_nothing(db, site):
    cam = Camera(camera_code="PLAIN", name="Plain", direction="ENTRY", is_simulated=True, cooldown_seconds=0)
    db.add(cam); db.commit()
    r = read(db, cam.id, "MH12AB1234")
    assert "booking" not in r and booking(db, site["people"]["asha"]["id"]).status == BookingStatus.CONFIRMED
    # low-confidence reads do not check anything in
    r = read(db, site["cams"]["ENTRY"], "MH12AB1234", conf=0.2)
    assert "booking" not in r


def test_camera_office_validation_and_bulk(client, site):
    h = site["admin"]
    r = client.post("/api/cameras", headers=h, json={"name": "X", "direction": "ENTRY", "is_simulated": True, "office_id": 9999})
    assert r.status_code == 400
    r = client.post("/api/cameras/bulk", headers=h, json={"dry_run": True, "check_connection": False, "cameras": [
        {"name": "Gate cam 2", "position": "Gate in", "ip_address": "10.9.0.1", "office": "gate office"},
        {"name": "Gate cam 3", "position": "Gate out", "ip_address": "10.9.0.2", "office": "Nowhere"}]}).json()
    assert r["lines"][0]["office"] == "Gate Office" and "Unknown office" in r["lines"][1]["errors"][0]
