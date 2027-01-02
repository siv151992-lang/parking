"""Reminders for vehicles parked 24 hours and 48 hours."""
from datetime import timedelta

import pytest

from app.models import Alert, ParkingSession
from app.services import long_stay, notify, settings_store
from app.services.timeutil import utcnow

from .conftest import login


def park(db, plate, hours_ago, status="ACTIVE"):
    s = ParkingSession(plate_number=plate, vehicle_type="CAR", category="CAR", status=status,
                       entry_time=utcnow() - timedelta(hours=hours_ago))
    db.add(s)
    db.commit()
    return s


def reminders(db):
    db.expire_all()
    return sorted((a.plate_number, a.data["hours"], a.severity) for a in db.query(Alert).filter(Alert.alert_type == "LONG_STAY"))


def test_24_and_48_hour_reminders(db):
    park(db, "MH12AB0001", 23)        # not yet
    car = park(db, "MH12AB0002", 25)  # 24 h reminder now
    park(db, "MH12AB0003", 30, status="CLOSED")  # left already: nothing
    assert long_stay.check(db) == 1
    db.commit()
    assert reminders(db) == [("MH12AB0002", 24.0, "WARNING")]
    assert long_stay.check(db) == 0   # once per limit, not every minute
    # a day later the same vehicle gets the 48 h reminder (the last limit is CRITICAL)
    car.entry_time = utcnow() - timedelta(hours=49)
    db.commit()
    assert long_stay.check(db) == 1
    db.commit()
    assert reminders(db) == [("MH12AB0002", 24.0, "WARNING"), ("MH12AB0002", 48.0, "CRITICAL")]
    assert long_stay.check(db) == 0
    a = db.query(Alert).filter(Alert.alert_type == "LONG_STAY").order_by(Alert.id.desc()).first()
    assert a.title == "Parked 48 hours: MH12AB0002" and "came in on" in a.message


def test_found_late_gets_one_reminder(db):
    park(db, "KA01AA1111", 60)        # e.g. the system was off: only the 48 h reminder, not two at once
    assert long_stay.check(db) == 1
    db.commit()
    assert reminders(db) == [("KA01AA1111", 48.0, "CRITICAL")]
    assert long_stay.check(db) == 0


def test_setting_changes_limits_and_can_switch_off(db):
    settings_store.update(db, {"parking_reminder_hours": "12;36"})
    db.commit()
    settings_store.invalidate()
    assert settings_store.get(db, "parking_reminder_hours") == "12, 36"
    park(db, "TN09ZZ0009", 13)
    assert long_stay.check(db) == 1
    settings_store.update(db, {"parking_reminder_hours": ""})
    db.commit()
    settings_store.invalidate()
    park(db, "TN09ZZ0010", 100)
    assert long_stay.check(db) == 0
    for bad in ("abc", "0", "1,2,3,4,5,6"):
        with pytest.raises(ValueError):
            settings_store.update(db, {"parking_reminder_hours": bad})


def test_settings_api_rejects_bad_hours(client):
    h = login(client)
    assert client.put("/api/settings", headers=h, json={"parking_reminder_hours": "soon"}).status_code == 400
    assert client.put("/api/settings", headers=h, json={"parking_reminder_hours": "24, 48, 72"}).status_code == 200


def test_reminders_are_always_emailed(db):
    cfg = {**settings_store.get_all(db), "notify_enabled": True, "notify_min_severity": "CRITICAL"}
    assert notify.wanted(cfg, {"severity": "WARNING", "data": {"reason": "long_stay"}})
    assert not notify.wanted(cfg, {"severity": "WARNING", "data": {"reason": "other"}})
    assert not notify.wanted({**cfg, "notify_enabled": False}, {"severity": "WARNING", "data": {"reason": "long_stay"}})


def test_maintenance_job_runs_it(db):
    from app.main import maintenance_tick
    park(db, "GJ01PP0001", 26)
    maintenance_tick({})
    assert reminders(db) == [("GJ01PP0001", 24.0, "WARNING")]
