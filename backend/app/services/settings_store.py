"""Runtime-editable system settings stored in the system_settings table."""
import threading
import time

from sqlalchemy.orm import Session

from ..models import SystemSetting

DEFAULTS: dict = {
    "facility_name": "Smart Parking Facility",
    "timezone": "Asia/Kolkata",
    # duplicate prevention
    "default_cooldown_seconds": 60,
    "reentry_auto_close_minutes": 15,
    # plate recognition
    "min_plate_length": 4,
    "max_plate_length": 12,
    "plate_regex": "",
    "fuzzy_match_enabled": True,
    "fuzzy_max_distance": 1,
    "unread_exit_matching": True,
    # alerts
    "duplicate_alerts_enabled": True,
    "suspicious_repeat_entries": 3,
    "suspicious_window_minutes": 30,
    "parking_reminder_hours": "24, 48",
    "capacity_alerts_enabled": True,
    # alerts sent outside the dashboard
    "notify_enabled": False,
    "notify_min_severity": "CRITICAL",
    "notify_email_to": "",
    "notify_telegram_chat_ids": "",
    "notify_simulated": False,
    # retention
    "detection_retention_days": 90,
    # office parking reservations
    "booking_max_days_ahead": 14,
    "booking_max_per_day": 1,
    "booking_min_minutes": 30,
    "booking_max_hours": 14,
    "booking_no_show_minutes": 30,
    "booking_checkin_early_minutes": 60,
    "visitor_bookings_enabled": True,
    "employee_signup_domains": "",
    # plate cameras and bookings
    "anpr_booking_checkin": True,
    "anpr_booking_checkout": True,
    "anpr_alert_unbooked": False,
}

DESCRIPTIONS = {
    "facility_name": "Name shown on reports and the dashboard",
    "timezone": "IANA timezone used for 'today' counters and reports",
    "default_cooldown_seconds": "Default cooldown for new cameras: same plate is ignored on the same direction for this many seconds",
    "reentry_auto_close_minutes": "If a plate re-enters while its session is older than this, the missed exit is auto-closed instead of flagged as duplicate",
    "min_plate_length": "Minimum characters for a valid registration number",
    "max_plate_length": "Maximum characters for a valid registration number",
    "plate_regex": "Optional regex every normalised plate must match (empty = any alphanumeric)",
    "fuzzy_match_enabled": "Match exits to sessions tolerating OCR confusions (O/0, I/1, B/8 ...)",
    "fuzzy_max_distance": "Maximum edit distance for fuzzy exit matching",
    "unread_exit_matching": "Match an unreadable exit plate to the oldest unreadable active session of the same category",
    "duplicate_alerts_enabled": "Raise an alert for duplicate entry attempts",
    "suspicious_repeat_entries": "Entries by the same plate within the window that are flagged suspicious",
    "suspicious_window_minutes": "Window for repeated entry detection",
    "parking_reminder_hours": "Remind when a vehicle has been parked this many hours (comma separated, e.g. 24, 48; empty = off). Sent by email / Telegram too when set up",
    "capacity_alerts_enabled": "Raise alerts when categories reach their threshold / capacity",
    "notify_enabled": "Also send alerts by email / Telegram (the mail server and bot token are set in .env)",
    "notify_min_severity": "Least important alert that is sent: INFO, WARNING or CRITICAL",
    "notify_email_to": "Email addresses that receive alerts, comma-separated",
    "notify_telegram_chat_ids": "Telegram chat IDs that receive alerts, comma-separated",
    "notify_simulated": "Also send alerts from simulated cameras",
    "detection_retention_days": "Raw detections (not transactions) older than this are purged",
    "booking_max_days_ahead": "Employees can reserve a slot at most this many days in advance",
    "booking_max_per_day": "Reservations per employee per day (visitor bookings not counted)",
    "booking_min_minutes": "Shortest reservation",
    "booking_max_hours": "Longest single reservation",
    "booking_no_show_minutes": "A reservation not checked in this many minutes after its start is released (no-show)",
    "booking_checkin_early_minutes": "How early before the start a vehicle can be checked in",
    "visitor_bookings_enabled": "Employees may reserve a slot for a visitor",
    "anpr_booking_checkin": "An office's entry plate camera checks in a booking of the vehicle it reads (within the check-in window)",
    "anpr_booking_checkout": "An office's exit plate camera checks out the parked booking of the vehicle it reads",
    "anpr_alert_unbooked": "Alert security when an office's entry camera reads a vehicle that has no booking there",
    "employee_signup_domains": "Email domains allowed to self-register, comma-separated (e.g. company.com). Empty: only admins create employee accounts",
}

_cache: dict = {}
_cache_time = 0.0
_lock = threading.Lock()
CACHE_TTL = 5.0


def get_all(db: Session) -> dict:
    global _cache, _cache_time
    with _lock:
        if time.monotonic() - _cache_time < CACHE_TTL and _cache:
            return dict(_cache)
        values = dict(DEFAULTS)
        for row in db.query(SystemSetting).all():
            if row.key in DEFAULTS:
                values[row.key] = row.value
        _cache, _cache_time = values, time.monotonic()
        return dict(values)


def get(db: Session, key: str):
    return get_all(db).get(key, DEFAULTS.get(key))


def update(db: Session, changes: dict) -> dict:
    global _cache_time
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise KeyError(key)
        expected = type(DEFAULTS[key])
        if expected is float and isinstance(value, int):
            value = float(value)
        if expected is int and isinstance(value, float) and value.is_integer():
            value = int(value)
        if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            raise ValueError(f"{key} must be {expected.__name__}")
        if key == "parking_reminder_hours":
            from .long_stay import fmt_hours, parse_hours
            value = ", ".join(fmt_hours(h) for h in parse_hours(value))  # raises ValueError for bad input
        if key == "notify_min_severity":
            value = value.strip().upper()
            if value not in ("INFO", "WARNING", "CRITICAL"):
                raise ValueError("notify_min_severity must be INFO, WARNING or CRITICAL")
        row = db.get(SystemSetting, key)
        if row:
            row.value = value
        else:
            db.add(SystemSetting(key=key, value=value))
    db.flush()
    with _lock:
        _cache_time = 0.0
    return get_all(db)


def invalidate():
    global _cache_time
    with _lock:
        _cache_time = 0.0
