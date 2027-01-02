"""Barrier gates (admin + controller endpoints) and digital parking tickets.

Controller endpoints (no login; the token in the URL is the controller's secret):
  GET  /api/gate/<token>/poll   -> {"open": bool, "pulse_ms": n, "reason": "..."}   (about every second)
  POST /api/gate/<token>/rfid   {"tag": "04A31F9C"} -> {"open": bool, "plate": "...", "message": "..."}
Digital ticket (no login; the link is the secret): GET /ticket/<token>
"""
import secrets
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import client_ip, require
from ..models import Camera, EntryTransaction, GateDevice, GateOpenPolicy, ParkingSession, SessionStatus
from ..services import gates, settings_store
from ..services.audit import audit
from ..services.timeutil import ensure_aware, facility_tz, utcnow

router = APIRouter(tags=["Gates and tickets"])
DEVICE_HEADERS = {"Cache-Control": "no-store"}
POLICIES = (GateOpenPolicy.REGISTERED, GateOpenPolicy.ANY, GateOpenPolicy.MANUAL)


class GateIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    direction: str = Field("ENTRY", pattern="^(ENTRY|EXIT)$")
    camera_id: int | None = None
    open_policy: str = Field(GateOpenPolicy.REGISTERED, pattern="^(REGISTERED|ANY|MANUAL)$")
    rfid_enabled: bool = True
    pulse_ms: int = Field(5000, ge=500, le=60000)
    is_active: bool = True


class GateUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    direction: str | None = Field(None, pattern="^(ENTRY|EXIT)$")
    camera_id: int | None = None
    open_policy: str | None = Field(None, pattern="^(REGISTERED|ANY|MANUAL)$")
    rfid_enabled: bool | None = None
    pulse_ms: int | None = Field(None, ge=500, le=60000)
    is_active: bool | None = None


class OpenIn(BaseModel):
    reason: str = Field("", max_length=120)


class RfidIn(BaseModel):
    tag: str = Field(min_length=1, max_length=64)


def _get(db: Session, gid: int) -> GateDevice:
    g = db.get(GateDevice, gid)
    if g is None:
        raise HTTPException(404, "Gate not found")
    return g


def _camera_ok(db: Session, camera_id: int | None):
    if camera_id is not None:
        cam = db.get(Camera, camera_id)
        if cam is None:
            raise HTTPException(400, "Camera not found")
        if cam.row_id:
            raise HTTPException(400, "Choose a gate camera, not a parking-row camera")


def _name_free(db: Session, name: str, gid: int = 0):
    if db.query(GateDevice.id).filter(func.lower(GateDevice.name) == name.lower(), GateDevice.id != gid).first():
        raise HTTPException(409, "A gate with this name already exists")


# ------------------------------------------------------------- administration
@router.get("/api/gates")
def list_gates(db: Session = Depends(get_db), _=Depends(require("gates.open"))):
    return [gates.gate_out(g) for g in db.query(GateDevice).order_by(GateDevice.name)]


@router.post("/api/gates", status_code=201)
def create_gate(body: GateIn, request: Request, db: Session = Depends(get_db), user=Depends(require("gates.manage"))):
    name = body.name.strip()
    _name_free(db, name)
    _camera_ok(db, body.camera_id)
    g = GateDevice(**{**body.model_dump(), "name": name}, token=gates.new_token())
    db.add(g)
    db.flush()
    audit(db, user, "CREATE_GATE", "gate", g.id, {"name": name}, client_ip(request))
    db.commit()
    return gates.gate_out(g)


@router.put("/api/gates/{gid}")
def update_gate(gid: int, body: GateUpdate, request: Request, db: Session = Depends(get_db),
                user=Depends(require("gates.manage"))):
    g = _get(db, gid)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        _name_free(db, changes["name"], gid)
    if "camera_id" in changes:
        _camera_ok(db, changes["camera_id"])
    for k, v in changes.items():
        setattr(g, k, v)
    audit(db, user, "UPDATE_GATE", "gate", gid, changes, client_ip(request))
    db.commit()
    return gates.gate_out(g)


@router.post("/api/gates/{gid}/new-link")
def new_gate_link(gid: int, request: Request, db: Session = Depends(get_db), user=Depends(require("gates.manage"))):
    g = _get(db, gid)
    g.token = gates.new_token()
    audit(db, user, "NEW_GATE_LINK", "gate", gid, {"name": g.name}, client_ip(request))
    db.commit()
    return gates.gate_out(g)


@router.delete("/api/gates/{gid}", status_code=204)
def delete_gate(gid: int, request: Request, db: Session = Depends(get_db), user=Depends(require("gates.manage"))):
    g = _get(db, gid)
    audit(db, user, "DELETE_GATE", "gate", gid, {"name": g.name}, client_ip(request))
    db.delete(g)
    db.commit()


@router.post("/api/gates/{gid}/open")
def open_gate(gid: int, body: OpenIn, request: Request, db: Session = Depends(get_db), user=Depends(require("gates.open"))):
    """Lift the barrier by hand (audit-logged). The controller does it on its next poll."""
    g = _get(db, gid)
    if not g.is_active:
        raise HTTPException(409, "This gate is switched off")
    return gates.manual_open(db, g, user, body.reason.strip(), client_ip(request))


# ----------------------------------------------------------------- controller
def _device(db: Session, token: str) -> GateDevice:
    g = db.query(GateDevice).filter(GateDevice.token == token, GateDevice.is_active.is_(True)).first()
    if g is None:
        raise HTTPException(404, "Unknown gate")
    return g


@router.get("/api/gate/{token}/poll")
def device_poll(token: str, request: Request, db: Session = Depends(get_db)):
    from fastapi.responses import JSONResponse
    return JSONResponse(gates.poll(db, _device(db, token), client_ip(request)), headers=DEVICE_HEADERS)


@router.post("/api/gate/{token}/rfid")
def device_rfid(token: str, body: RfidIn, request: Request, db: Session = Depends(get_db)):
    from fastapi.responses import JSONResponse
    return JSONResponse(gates.rfid_read(db, _device(db, token), body.tag, client_ip(request)), headers=DEVICE_HEADERS)


# ------------------------------------------------------------- digital ticket
@router.post("/api/sessions/{sid}/ticket")
def ticket_link(sid: int, request: Request, db: Session = Depends(get_db), user=Depends(require("vehicles.view"))):
    """The digital parking ticket link of a visit (made on first use)."""
    s = db.get(ParkingSession, sid)
    if s is None:
        raise HTTPException(404, "Parking visit not found")
    if not s.ticket_token:
        s.ticket_token = secrets.token_urlsafe(16)
        audit(db, user, "TICKET_LINK", "session", sid, {"plate": s.plate_number}, client_ip(request))
        db.commit()
    return {"path": f"/ticket/{s.ticket_token}"}


def _dur(seconds: float) -> str:
    m = int(seconds // 60)
    d, rest = divmod(m, 24 * 60)
    h, mi = divmod(rest, 60)
    return (f"{d} d " if d else "") + f"{h} h {mi:02d} min"


@router.get("/ticket/{token}", response_class=HTMLResponse, include_in_schema=False)
def ticket_page(token: str, db: Session = Depends(get_db)):
    """Digital parking ticket: vehicle, entry time, time parked (live while inside). Refreshes every minute."""
    s = db.query(ParkingSession).filter(ParkingSession.ticket_token == token).first() if len(token) >= 16 else None
    if s is None:
        raise HTTPException(404, "Ticket not found")
    tz = facility_tz(db)
    facility = settings_store.get(db, "facility_name") or "Parking"
    entry = ensure_aware(s.entry_time).astimezone(tz)
    inside = s.status == SessionStatus.ACTIVE
    end = utcnow() if inside else ensure_aware(s.exit_time or s.entry_time)
    src = db.query(EntryTransaction.source).filter(EntryTransaction.session_id == s.id).order_by(EntryTransaction.id).first()
    gate = s.entry_camera.name if s.entry_camera else {"RFID": "RFID card", "MANUAL": "Entered by the guard"}.get(
        src[0] if src else "", "Gate")
    rows = [("Vehicle", s.plate_number or "Plate not read"), ("Entered", f"{entry:%d %b %Y, %H:%M}"), ("Gate", gate)]
    if not inside and s.exit_time:
        rows.append(("Left", f"{ensure_aware(s.exit_time).astimezone(tz):%d %b %Y, %H:%M}"))
    rows.append(("Time parked", _dur((end - ensure_aware(s.entry_time)).total_seconds())))
    cells = "".join(f"<dt>{escape(k)}</dt><dd>{escape(v)}</dd>" for k, v in rows)
    state = ("Inside", "in") if inside else ("Left", "out")
    refresh = '<meta http-equiv="refresh" content="60">' if inside else ""
    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">{refresh}<meta name="robots" content="noindex">
<title>Parking ticket {escape(s.plate_number or "")}</title>
<style>
body{{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Arial,sans-serif;background:#eef2f7;color:#0f172a;display:flex;justify-content:center;padding:24px}}
.t{{background:#fff;border-radius:16px;box-shadow:0 4px 24px #0b254522;max-width:380px;width:100%;overflow:hidden}}
header{{background:#0b2545;color:#fff;padding:18px 20px}}h1{{margin:0;font-size:18px}}header p{{margin:4px 0 0;opacity:.8;font-size:13px}}
.plate{{font:700 28px/1.2 ui-monospace,Menlo,Consolas,monospace;letter-spacing:2px;text-align:center;margin:20px;padding:10px;border:3px solid #0f172a;border-radius:8px}}
dl{{display:grid;grid-template-columns:auto 1fr;gap:10px 16px;margin:0 20px 16px;font-size:15px}}dt{{color:#64748b}}dd{{margin:0;font-weight:600;text-align:right}}
.s{{margin:0 20px 20px;text-align:center;border-radius:999px;padding:8px;font-weight:700}}.in{{background:#d1fae5;color:#065f46}}.out{{background:#e2e8f0;color:#334155}}
footer{{font-size:12px;color:#64748b;text-align:center;padding:0 20px 18px}}
</style></head><body><main class="t"><header><h1>{escape(facility)}</h1><p>Digital parking ticket</p></header>
<div class="plate">{escape(s.plate_number or "-")}</div><dl>{cells}</dl><p class="s {state[1]}">{state[0]}</p>
<footer>Ticket #{s.id}. Keep this page: it shows your parking time.</footer></main></body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
