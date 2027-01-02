"""With simulation off (the default) only real cameras exist for the user; demo data can be removed."""
from app.config import Settings, settings
from app.models import Camera, EntryTransaction, ParkingSession, VehicleDetection
from app.remove_demo import remove_simulated
from app.services.counting import DetectionEvent, manual_entry, process_detection

from .conftest import login


def test_off_by_default():
    assert Settings.model_fields["SIMULATION_ENABLED"].default is False


def test_simulated_cameras_are_hidden_and_refused(client, db, cameras, monkeypatch):
    monkeypatch.setattr(settings, "SIMULATION_ENABLED", False)
    db.add(Camera(camera_code="R1", name="Real gate", direction="ENTRY", rtsp_url="rtsp://10.0.0.9/1", is_enabled=False))
    db.commit()
    h = login(client)
    assert [c["name"] for c in client.get("/api/cameras", headers=h).json()] == ["Real gate"]
    assert client.get("/api/auth/me", headers=h).json()["simulation"] is False
    s = client.get("/api/dashboard/stats", headers=h).json()
    assert s["cameras_total"] == 1 and s["simulated_cameras"] == 0
    assert client.post("/api/cameras", headers=h, json={"name": "x", "direction": "ENTRY", "is_simulated": True}).status_code == 403
    assert client.post("/api/cameras/inject-detection", headers=h,
                       json={"camera_id": cameras["entry"], "plate_number": "MH12AB1234"}).status_code == 403


def test_remove_demo_keeps_real_data(db, cameras, admin):
    process_detection(db, cameras["entry"], DetectionEvent("MH12AB1234", 0.95, is_simulated=True))
    process_detection(db, cameras["exit"], DetectionEvent("ZZ99ZZ9999", 0.95, is_simulated=True))
    real = Camera(camera_code="R1", name="Real gate", direction="ENTRY", rtsp_url="rtsp://10.0.0.9/1")
    db.add(real)
    db.commit()
    process_detection(db, real.id, DetectionEvent("TN01AB1234", 0.95))
    manual_entry(db, admin, "TN02AB1234", "CAR", None)
    out = remove_simulated(db)
    assert out["cameras"] == 3 and out["parking sessions"] == 1 and out["exits"] == 1
    assert [c.name for c in db.query(Camera)] == ["Real gate"]
    assert {s.plate_number for s in db.query(ParkingSession)} == {"TN01AB1234", "TN02AB1234"}
    assert db.query(EntryTransaction).count() == 2 and db.query(VehicleDetection).count() == 1


def test_remove_demo_switches_off_demo_logins(db):
    from app.models import User
    from app.security import hash_password

    db.add_all([
        User(username="manager", email="m@x.local", role="PARKING_MANAGER", hashed_password=hash_password("Manager@123")),
        User(username="asha", email="a@x.local", role="EMPLOYEE", hashed_password=hash_password("Employee@123")),
        # a real person called vikram who set their own password keeps the account
        User(username="vikram", email="v@x.local", role="EMPLOYEE", hashed_password=hash_password("Own-pass-42")),
    ])
    db.commit()
    out = remove_simulated(db)
    assert out["demo logins switched off"] == 2
    db.expire_all()
    active = {u.username: u.is_active for u in db.query(User).filter(User.username.in_(["manager", "asha", "vikram"]))}
    assert active == {"manager": False, "asha": False, "vikram": True}
