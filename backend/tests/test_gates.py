"""Barrier gates, RFID cards, digital tickets and office search (master spec 3B / 3D)."""
from datetime import timedelta

from app.models import Alert, Camera, Direction, EntryTransaction, ParkingSession, User, Vehicle
from app.security import hash_password
from app.services import gates
from app.services.counting import DetectionEvent, process_detection
from app.services.timeutil import utcnow

from .conftest import login


def real_camera(db, code, direction):
    cam = Camera(camera_code=code, name=f"Gate cam {code}", direction=direction, is_simulated=False,
                 is_enabled=False, cooldown_seconds=60, min_plate_confidence=0.6)
    db.add(cam)
    db.commit()
    return cam.id


def make_gate(client, h, **kw):
    r = client.post("/api/gates", headers=h, json={"name": "Main barrier", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def poll(client, g):
    r = client.get(g["feeds"]["poll"])
    assert r.status_code == 200
    return r.json()


def read(db, cam, plate, sim=False, t=None):
    return process_detection(db, cam, DetectionEvent(plate_text=plate, plate_confidence=0.95, is_simulated=sim,
                                                     timestamp=t or utcnow()))


def test_camera_opens_barrier_for_registered_vehicles_only(client, db):
    h = login(client)
    cam = real_camera(db, "G1", Direction.ENTRY)
    g = make_gate(client, h, camera_id=cam)
    assert poll(client, g)["open"] is False
    db.add(Vehicle(plate_number="MH12AB1111", is_reserved=True))
    db.commit()
    r = read(db, cam, "MH12AB1111")
    assert r["status"] == "ENTRY_CREATED" and r["gates"][0]["open"] is True
    p = poll(client, g)
    assert p["open"] is True and "MH12AB1111" in p["reason"] and p["pulse_ms"] == 5000
    assert poll(client, g)["open"] is False                    # the command is handed over once
    # an unknown visitor: counted, but the barrier waits for the guard
    r = read(db, cam, "KA01ZZ2222")
    assert r["status"] == "ENTRY_CREATED" and r["gates"][0]["open"] is False
    assert poll(client, g)["open"] is False
    # the guard opens it by hand
    assert client.post(f"/api/gates/{g['id']}/open", headers=h, json={"reason": "visitor"}).json()["queued"] is True
    assert poll(client, g)["open"] is True
    listed = client.get("/api/gates", headers=h).json()[0]
    assert listed["online"] is True and "visitor" in listed["last_open_reason"]


def test_exit_gate_any_policy_blacklist_and_simulation(client, db):
    h = login(client)
    cam = real_camera(db, "G2", Direction.EXIT)
    g = make_gate(client, h, camera_id=cam, direction="EXIT", open_policy="ANY")
    read(db, cam, "TN01AA0001")
    assert poll(client, g)["open"] is True
    db.add(Vehicle(plate_number="TN01BL0001", is_blacklisted=True))
    db.commit()
    read(db, cam, "TN01BL0001", t=utcnow() + timedelta(minutes=5))
    assert poll(client, g)["open"] is False
    # simulated cameras never move a real barrier
    sim = Camera(camera_code="S1", name="Sim", direction=Direction.EXIT, is_simulated=True, cooldown_seconds=0)
    db.add(sim)
    db.commit()
    client.put(f"/api/gates/{g['id']}", headers=h, json={"camera_id": sim.id})
    read(db, sim.id, "TN01AA0002", sim=True)
    assert poll(client, g)["open"] is False


def test_old_commands_expire(client, db):
    h = login(client)
    g = make_gate(client, h)
    client.post(f"/api/gates/{g['id']}/open", headers=h, json={})
    from app.models import GateDevice
    gd = db.get(GateDevice, g["id"])
    gd.pending_open_at = utcnow() - timedelta(seconds=gates.COMMAND_SECONDS + 5)
    db.commit()
    assert poll(client, g)["open"] is False                    # the car has gone: do not lift it now


def test_rfid_card_counts_and_opens(client, db):
    h = login(client)
    g = make_gate(client, h)
    v = client.post("/api/vehicles", headers=h, json={"plate_number": "DL01CA1234", "rfid_tag": "04:a3 1f-9c"}).json()
    assert v["rfid_tag"] == "04A31F9C"
    assert client.post("/api/vehicles", headers=h, json={"plate_number": "DL01CA9999", "rfid_tag": "04a31f9c"}).status_code == 409
    r = client.post(g["feeds"]["rfid"], json={"tag": "04 A3 1F 9C"}).json()
    assert r["open"] is True and r["plate"] == "DL01CA1234" and r["status"] == "ENTRY_CREATED"
    sid = db.query(EntryTransaction).filter(EntryTransaction.plate_number == "DL01CA1234").one().session_id
    assert "RFID card" in client.get(client.post(f"/api/sessions/{sid}/ticket", headers=h).json()["path"]).text
    e = db.query(EntryTransaction).filter(EntryTransaction.plate_number == "DL01CA1234").one()
    assert e.source == "RFID"
    # unknown card: no entry, one alert
    r = client.post(g["feeds"]["rfid"], json={"tag": "DEADBEEF"}).json()
    assert r["open"] is False and r["message"] == "Unknown card"
    client.post(g["feeds"]["rfid"], json={"tag": "DEADBEEF"})
    assert db.query(Alert).filter(Alert.title.like("Unknown RFID card%")).count() == 1
    # blacklisted vehicle's card: refused
    client.put(f"/api/vehicles/{v['id']}", headers=h, json={"is_blacklisted": True})
    assert client.post(g["feeds"]["rfid"], json={"tag": "04A31F9C"}).json()["open"] is False
    # RFID switched off for the gate
    client.put(f"/api/gates/{g['id']}", headers=h, json={"rfid_enabled": False})
    assert client.post(g["feeds"]["rfid"], json={"tag": "04A31F9C"}).json()["message"] == "RFID is off for this gate"


def test_gate_links_and_permissions(client, db):
    h = login(client)
    g = make_gate(client, h)
    assert client.get("/api/gate/not-a-token/poll").status_code == 404
    r = client.post(f"/api/gates/{g['id']}/new-link", headers=h).json()
    assert client.get(g["feeds"]["poll"]).status_code == 404 and client.get(r["feeds"]["poll"]).status_code == 200
    client.put(f"/api/gates/{g['id']}", headers=h, json={"is_active": False})
    assert client.get(r["feeds"]["poll"]).status_code == 404
    assert client.post("/api/gates", headers=h, json={"name": "main BARRIER"}).status_code == 409
    db.add(User(username="guard", email="g@x.local", role="SECURITY_OPERATOR", hashed_password=hash_password("Guard-pw-1")))
    db.add(User(username="emp", email="e@x.local", role="EMPLOYEE", hashed_password=hash_password("Emp-pw-12")))
    db.commit()
    hg, he = login(client, "guard", "Guard-pw-1"), login(client, "emp", "Emp-pw-12")
    client.put(f"/api/gates/{g['id']}", headers=h, json={"is_active": True})
    assert client.post(f"/api/gates/{g['id']}/open", headers=hg, json={}).status_code == 200   # guards may open
    assert client.post("/api/gates", headers=hg, json={"name": "x"}).status_code == 403         # but not set up
    assert client.get("/api/gates", headers=he).status_code == 403


def test_digital_ticket(client, db, cameras):
    h = login(client)
    read(db, cameras["entry"], "MH14TT4321")
    s = db.query(ParkingSession).filter(ParkingSession.plate_number == "MH14TT4321").one()
    path = client.post(f"/api/sessions/{s.id}/ticket", headers=h).json()["path"]
    assert path == client.post(f"/api/sessions/{s.id}/ticket", headers=h).json()["path"]   # same link every time
    page = client.get(path)
    assert page.status_code == 200 and "MH14TT4321" in page.text and "Inside" in page.text and "Entry 1" in page.text
    assert client.get("/ticket/short").status_code == 404 and client.get("/ticket/" + "x" * 22).status_code == 404
    read(db, cameras["exit"], "MH14TT4321", t=utcnow() + timedelta(hours=2, minutes=5))
    page = client.get(path)
    assert "Left" in page.text and "2 h 05 min" in page.text
    assert client.post("/api/sessions/999999/ticket", headers=h).status_code == 404


def test_office_search_covered_and_facilities(client):
    h = login(client)
    o = client.post("/api/offices", headers=h, json={"name": "Riverside Office", "city": "Pune", "is_covered": True,
                                                    "facilities": ["CCTV", " Lift "]}).json()
    assert o["is_covered"] is True and o["facilities"] == ["CCTV", "Lift"]
    client.post("/api/offices", headers=h, json={"name": "Hill Office", "city": "Nashik"})
    assert [x["name"] for x in client.get("/api/offices", headers=h, params={"q": "pune"}).json()] == ["Riverside Office"]
    assert client.get("/api/offices", headers=h, params={"q": "nowhere"}).json() == []
    r = client.put(f"/api/offices/{o['id']}", headers=h, json={"is_covered": False, "facilities": []}).json()
    assert r["is_covered"] is False and r["facilities"] == []
    assert client.post("/api/offices", headers=h, json={"name": "Bad", "facilities": ["x" * 41]}).status_code == 422
