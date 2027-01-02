"""Reminders for vehicles parked a long time (default: after 24 hours and again after 48 hours).

Runs from the maintenance job every minute. Each vehicle inside gets one reminder per limit.
The reminder is an alert (dashboard, Alerts page, live notification) and, when email / Telegram
are set up, is always sent there too, whatever the minimum alert level is.
"""
from datetime import timedelta

from sqlalchemy.orm import Session

from ..models import Alert, AlertType, Camera, ParkingSession, SessionStatus, Severity
from . import settings_store
from .alerts import create_alert
from .timeutil import ensure_aware, facility_tz, utcnow

REASON = "long_stay"
MAX_LIMITS = 5


def parse_hours(value) -> list[float]:
    """"24, 48" -> [24.0, 48.0]. Raises ValueError for anything else."""
    parts = [p.strip() for p in str(value or "").replace(";", ",").split(",") if p.strip()]
    if len(parts) > MAX_LIMITS:
        raise ValueError(f"At most {MAX_LIMITS} reminder times")
    hours = []
    for p in parts:
        h = float(p)
        if not 0.5 <= h <= 24 * 90:
            raise ValueError("Reminder hours must be between 0.5 and 2160")
        hours.append(h)
    return sorted(set(hours))


def fmt_hours(h: float) -> str:
    return f"{int(h)}" if float(h).is_integer() else f"{h:g}"


def check(db: Session) -> int:
    """Create the reminders that are due. Returns how many were created (caller commits)."""
    try:
        limits = parse_hours(settings_store.get(db, "parking_reminder_hours"))
    except ValueError:
        limits = [24.0, 48.0]
    if not limits:
        return 0
    now = utcnow()
    tz = facility_tz(db)
    oldest_due = now - timedelta(hours=limits[0])
    sessions = (db.query(ParkingSession)
                .filter(ParkingSession.status == SessionStatus.ACTIVE, ParkingSession.entry_time < oldest_due)
                .order_by(ParkingSession.entry_time).limit(500).all())
    if not sessions:
        return 0
    sent: dict[int, set] = {}
    for a in db.query(Alert).filter(Alert.session_id.in_([s.id for s in sessions])):
        d = a.data or {}
        if d.get("reason") == REASON:
            sent.setdefault(a.session_id, set()).update(float(x) for x in (d.get("covers") or [d.get("hours", 0)]))
        elif d.get("reason") == "overstay":  # the single alert of earlier versions counts as the first reminder
            sent.setdefault(a.session_id, set()).add(limits[0])
    cams = {c.id: c.name for c in db.query(Camera.id, Camera.name)}
    created = 0
    for s in sessions:
        inside = now - ensure_aware(s.entry_time)
        due = [h for h in limits if inside >= timedelta(hours=h) and h not in sent.get(s.id, set())]
        if not due:
            continue
        h = max(due)
        who = s.plate_number or "vehicle with an unread plate"
        since = ensure_aware(s.entry_time).astimezone(tz)
        gate = cams.get(s.entry_camera_id) or "manual entry"
        create_alert(
            db, AlertType.LONG_STAY, Severity.CRITICAL if h == limits[-1] else Severity.WARNING,
            f"Parked {fmt_hours(h)} hours: {who}",
            f"{who} has been inside for {fmt_hours(h)} hours: it came in on {since:%d %b %Y at %H:%M} ({gate}) "
            "and has not left. Check the vehicle, or record its exit if it already left.",
            session_id=s.id, plate_number=s.plate_number, is_simulated=s.is_simulated,
            # `covers`: the lower limits are done too (a vehicle found at 50 h gets one reminder, not two)
            data={"reason": REASON, "hours": h, "covers": [x for x in limits if x <= h], "entry_time": since.isoformat()},
        )
        sent.setdefault(s.id, set()).update(x for x in limits if x <= h)
        created += 1
    return created
