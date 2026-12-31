"""Direction of travel: one-way gates ignore wrong-way vehicles, two-way gates count both ways."""
import pytest

from app.anpr.tracker import VehicleTracker, resolve_direction
from app.models import Alert, Camera, DetectionStatus, ParkingSession, SessionStatus, VehicleDetection
from app.services.counting import DetectionEvent, process_detection

from .conftest import login
from .test_tracker import drive

ZONE = {"polygon": [[0.05, 0.25], [0.95, 0.25], [0.95, 0.98], [0.05, 0.98]], "trigger_line": 0.62}
DOWN, UP = list(range(200, 530, 6)), list(range(525, 150, -6))


@pytest.mark.parametrize("ys,movement", [(DOWN, "down"), (UP, "up")])
def test_movement_is_measured(ys, movement):
    events = drive(VehicleTracker({**ZONE, "flow": "down"}), ys)
    assert [e.movement for e in events] == [movement]


def test_vehicle_starting_near_the_line_with_jitter():
    """The box jumps over the line while the vehicle stands: wait for real movement."""
    ys = [334, 337, 333, 338] * 20 + list(range(334, 150, -6))
    events = drive(VehicleTracker({**ZONE, "flow": "down"}), ys)
    assert [e.movement for e in events] == ["up"]


def test_parked_vehicle_is_not_counted_when_direction_is_checked():
    assert drive(VehicleTracker({**ZONE, "flow": "down"}), [400] * 200) == []


def test_waiting_at_barrier_counts_once_with_direction():
    ys = list(range(200, 300, 5)) + [300] * 200 + list(range(300, 530, 5))
    events = drive(VehicleTracker({**ZONE, "flow": "down"}), ys)
    assert [e.movement for e in events] == ["down"]


def test_resolve_direction():
    assert resolve_direction("ENTRY", None, "up") == ("ENTRY", False)  # not set up: as before
    one, two = {"flow": "down"}, {"flow": "down", "opposite": "count"}
    assert resolve_direction("ENTRY", one, "down") == ("ENTRY", False)
    assert resolve_direction("ENTRY", one, "up") == ("EXIT", True)
    assert resolve_direction("ENTRY", two, "up") == ("EXIT", False)
    assert resolve_direction("EXIT", {"flow": "up", "opposite": "count"}, "down") == ("ENTRY", False)


def ev(**kw):
    return DetectionEvent(plate_text="MH12AB1234", plate_confidence=0.95, **kw)


def test_two_way_camera_opens_and_closes_the_session(db, cameras):
    process_detection(db, cameras["entry"], ev(direction="ENTRY"))
    r = process_detection(db, cameras["entry"], ev(direction="EXIT"))
    assert r["status"] == DetectionStatus.EXIT_RECORDED and r["match"] == "MATCHED"
    assert db.query(ParkingSession).filter_by(status=SessionStatus.ACTIVE).count() == 0


def test_wrong_way_is_recorded_and_alerted_but_not_counted(db, cameras):
    r = process_detection(db, cameras["entry"], ev(direction="EXIT", wrong_way=True))
    assert r["status"] == DetectionStatus.WRONG_WAY
    assert db.query(ParkingSession).count() == 0
    assert db.query(VehicleDetection).one().status == DetectionStatus.WRONG_WAY
    assert "Wrong way" in db.query(Alert).one().title


def test_worker_uses_the_movement(db, cameras):
    from app.anpr.worker import CameraWorker
    w = CameraWorker(cameras["entry"])
    zone = {**ZONE, "flow": "down", "opposite": "count"}
    cfg = {"direction": "ENTRY", "zone": zone, "code": "E1"}
    for ys in (DOWN, UP):
        for e in drive(VehicleTracker(zone), ys):
            w._handle_event(e, cfg, True)
    assert [d.direction for d in db.query(VehicleDetection).order_by(VehicleDetection.id)] == ["ENTRY", "EXIT"]
    assert db.query(ParkingSession).one().status == SessionStatus.CLOSED


def test_camera_api_saves_direction_settings(client, db, cameras):
    h, cid = login(client), cameras["entry"]
    r = client.put(f"/api/cameras/{cid}", headers=h, json={"detection_zone": {**ZONE, "flow": "up", "opposite": "count"}})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Camera, cid).detection_zone["opposite"] == "count"
    assert client.put(f"/api/cameras/{cid}", headers=h, json={"detection_zone": {**ZONE, "flow": "left"}}).status_code == 422
