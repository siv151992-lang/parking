"""Barrier gates and RFID cards.

A gate controller (ESP32 + relay / servo, optionally an RFID reader) has a secret token. It
  * polls  GET  /api/gate/<token>/poll  about every second: {"open": true} tells it to lift the barrier;
  * posts  POST /api/gate/<token>/rfid  {"tag": "..."} when a card is read: the answer says open or not.

The barrier is opened
  * by the gate's plate camera, when it counts a vehicle the gate's rule allows (REGISTERED: employee
    and reserved vehicles; ANY: every vehicle that is not blacklisted; MANUAL: never automatically);
  * by a known RFID card (not blacklisted), which is also counted as the vehicle's entry / exit;
  * by hand, with the Open button (audit-logged).
Simulated cameras never open a real barrier.
"""
from __future__ import annotations

import re
import secrets
from datetime import timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import (AlertType, Camera, DetectionStatus, GateDevice, GateOpenPolicy, Severity, TxSource, User,
                      Vehicle)
from .alerts import create_alert
from .audit import audit
from .timeutil import ensure_aware, utcnow

COMMAND_SECONDS = 15   # an open command not collected within this time is dropped (the vehicle has gone)
ONLINE_SECONDS = 20    # a controller that polled within this time is online
SEEN_WRITE_SECONDS = 5
# UNMATCHED: leaving, but never seen coming in (e.g. parked before the system was installed): still let it out
OPENING_STATUSES = {DetectionStatus.ENTRY_CREATED, DetectionStatus.EXIT_RECORDED, DetectionStatus.DUPLICATE, "UNMATCHED"}
_TAG = re.compile(r"[^0-9A-Z]")


def normalize_tag(tag: str | None) -> str:
    """'04:a3 1f-9c' -> '04A31F9C' (card readers print the same number in different ways)."""
    return _TAG.sub("", (tag or "").upper())[:32]


def new_token() -> str:
    return secrets.token_urlsafe(18)


def is_online(g: GateDevice) -> bool:
    return bool(g.last_seen_at) and (utcnow() - ensure_aware(g.last_seen_at)).total_seconds() < ONLINE_SECONDS


def allowed(policy: str, vehicle: Vehicle | None, *, rfid: bool = False) -> tuple[bool, str]:
    """(open?, why) for a vehicle at a gate with this rule."""
    if vehicle is not None and vehicle.is_blacklisted:
        return False, "blacklisted vehicle"
    if policy == GateOpenPolicy.MANUAL:
        return False, "this gate opens by hand only"
    if rfid:
        return True, "RFID card"
    if policy == GateOpenPolicy.ANY:
        return True, "vehicle counted"
    if vehicle is not None and (vehicle.owner_user_id or vehicle.is_reserved or vehicle.rfid_tag):
        return True, "registered vehicle"
    return False, "not a registered vehicle: open by hand if allowed"


def request_open(db: Session, g: GateDevice, reason: str):
    """Queue an open command for the controller's next poll (caller commits)."""
    g.pending_open_at, g.pending_reason = utcnow(), reason[:160]


def on_detection(db: Session, camera: Camera | None, plate: str | None, status: str, *,
                 is_simulated: bool, source: str) -> list[dict]:
    """Called by the counting engine after a gate camera's read. Returns what each linked gate did."""
    if camera is None or is_simulated or source == TxSource.RFID or status not in OPENING_STATUSES:
        return []
    gates = db.query(GateDevice).filter(GateDevice.camera_id == camera.id, GateDevice.is_active.is_(True)).all()
    if not gates:
        return []
    vehicle = db.query(Vehicle).filter(Vehicle.plate_number == plate).first() if plate else None
    out = []
    for g in gates:
        ok, why = allowed(g.open_policy, vehicle) if plate else (False, "plate not read: open by hand if allowed")
        if ok:
            request_open(db, g, f"{plate}: {why}")
        out.append({"gate": g.name, "open": ok, "reason": why})
    return out


def poll(db: Session, g: GateDevice, ip: str | None) -> dict:
    """The controller's poll: hands over a waiting open command once. Commits."""
    now = utcnow()
    out = {"open": False, "pulse_ms": g.pulse_ms, "reason": ""}
    changed = False
    # polled about every second: write "last seen" only every few seconds (online needs < ONLINE_SECONDS)
    if g.last_seen_at is None or (now - ensure_aware(g.last_seen_at)).total_seconds() >= SEEN_WRITE_SECONDS \
            or g.last_seen_ip != ip:
        g.last_seen_at, g.last_seen_ip = now, ip
        changed = True
    if g.pending_open_at is not None:
        if (now - ensure_aware(g.pending_open_at)).total_seconds() <= COMMAND_SECONDS:
            out.update(open=True, reason=g.pending_reason)
            g.last_open_at, g.last_open_reason = now, g.pending_reason
        g.pending_open_at, g.pending_reason = None, ""
        changed = True
    if changed:
        db.commit()
    return out


def manual_open(db: Session, g: GateDevice, user: User, reason: str, ip: str | None) -> dict:
    request_open(db, g, f"opened by {user.full_name or user.username}" + (f": {reason}" if reason else ""))
    audit(db, user, "GATE_OPEN", "gate", g.id, {"gate": g.name, "reason": reason, "online": is_online(g)}, ip)
    db.commit()
    return {"queued": True, "online": is_online(g)}


def rfid_read(db: Session, g: GateDevice, tag: str, ip: str | None) -> dict:
    """A card was read at the gate: count the vehicle in / out and answer open or not. Commits."""
    from .counting import DetectionEvent, process_detection  # local import: counting imports this module

    g.last_seen_at, g.last_seen_ip = utcnow(), ip
    tag = normalize_tag(tag)
    if not g.rfid_enabled:
        db.commit()
        return {"open": False, "message": "RFID is off for this gate"}
    if len(tag) < 4:
        db.commit()
        return {"open": False, "message": "Card not read"}
    vehicle = db.query(Vehicle).filter(func.upper(Vehicle.rfid_tag) == tag).first()
    if vehicle is None:
        create_alert(db, AlertType.SUSPICIOUS_VEHICLE, Severity.WARNING, f"Unknown RFID card at {g.name}",
                     f"Card {tag} is not linked to any vehicle. If it is ours, add it to the vehicle: Vehicle History, Registered vehicles, edit, RFID card number.",
                     data={"reason": "unknown_rfid", "tag": tag, "gate_id": g.id}, dedupe_seconds=300,
                     plate_number=None)
        db.commit()
        return {"open": False, "message": "Unknown card"}
    ok, why = allowed(g.open_policy, vehicle, rfid=True)
    if not ok:
        if vehicle.is_blacklisted:
            create_alert(db, AlertType.SUSPICIOUS_VEHICLE, Severity.CRITICAL,
                         f"Blacklisted vehicle card at {g.name}: {vehicle.plate_number}",
                         "The barrier was not opened.", plate_number=vehicle.plate_number,
                         data={"reason": "blacklisted_rfid", "gate_id": g.id}, dedupe_seconds=300)
        db.commit()
        return {"open": False, "plate": vehicle.plate_number, "message": why}
    db.commit()
    res = process_detection(db, g.camera_id, DetectionEvent(
        plate_text=vehicle.plate_number, plate_confidence=1.0, vehicle_type=vehicle.vehicle_type,
        direction=g.direction, source=TxSource.RFID))
    g = db.get(GateDevice, g.id)
    g.last_open_at, g.last_open_reason = utcnow(), f"{vehicle.plate_number}: RFID card"
    db.commit()
    return {"open": True, "plate": vehicle.plate_number, "status": res.get("status"), "pulse_ms": g.pulse_ms,
            "message": f"Welcome {vehicle.plate_number}" if g.direction == "ENTRY" else f"Goodbye {vehicle.plate_number}"}


def gate_out(g: GateDevice) -> dict:
    return {
        "id": g.id, "name": g.name, "token": g.token, "direction": g.direction, "camera_id": g.camera_id,
        "camera_name": g.camera.name if g.camera else None, "open_policy": g.open_policy,
        "rfid_enabled": g.rfid_enabled, "pulse_ms": g.pulse_ms, "is_active": g.is_active,
        "online": is_online(g), "last_seen_at": g.last_seen_at, "last_seen_ip": g.last_seen_ip,
        "last_open_at": g.last_open_at, "last_open_reason": g.last_open_reason,
        "waiting_command": g.pending_open_at is not None
        and (utcnow() - ensure_aware(g.pending_open_at)) < timedelta(seconds=COMMAND_SECONDS),
        "feeds": {"poll": f"/api/gate/{g.token}/poll", "rfid": f"/api/gate/{g.token}/rfid"},
    }
