"""Content for LED boards / TVs outside the car park (free spaces).

A board's controller polls a feed (text, JSON or a web page) by the board's secret token.
Content is cached for a few seconds, so many boards polling often do not load the server,
and "last seen" is written at most every 30 s.
"""
from __future__ import annotations

import threading
import time
import unicodedata
from datetime import timedelta

from sqlalchemy.orm import Session

from ..models import DisplaySign, Office
from .occupancy import snapshot
from .rows import rows_snapshot
from .timeutil import utcnow

CACHE_SECONDS = 3.0
SEEN_WRITE_SECONDS = 30.0
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def led_text(text: str) -> str:
    """Upper-case ASCII: most LED controller fonts have nothing else."""
    ascii_ = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " ".join(ascii_.upper().split())


def line(label: str, value: str, width: int) -> str:
    """'ROW A        12' : label left, value right, exactly `width` characters when possible."""
    label, value = led_text(label), led_text(value)
    room = max(1, width - len(value) - 1)
    return f"{label[:room]:<{room}} {value}"


def _value(free: int, capacity: int, full_text: str) -> tuple[str, bool]:
    full = capacity > 0 and free <= 0
    return (full_text if full else str(max(0, free))), full


def _office_free(db: Session, office: Office) -> tuple[int, int]:
    """Bookable (non-visitor) office slots free right now, and their number."""
    from .bookings import slot_states

    now = utcnow()
    states = [x for x in slot_states(db, office, now, now + timedelta(minutes=1)) if not x["slot"].is_visitor]
    return sum(1 for x in states if x["state"] == "AVAILABLE"), len(states)


def build(db: Session, sign: DisplaySign) -> dict:
    w = max(8, min(64, sign.line_width or 16))
    out: dict = {"name": sign.name, "title": led_text(sign.title), "updated_at": utcnow().isoformat(),
                 "total": None, "rows": [], "offices": [], "lines": []}
    if sign.title:
        out["lines"].append(led_text(sign.title)[:w])
    if sign.show_total:
        occ = snapshot(db)
        value, full = _value(occ["available"], occ["total_capacity"], sign.full_text)
        out["total"] = {"free": occ["available"], "capacity": occ["total_capacity"], "full": full, "text": value}
        out["lines"].append(line("FREE", value, w))
    if sign.show_rows:
        wanted = set(sign.row_ids or [])
        for r in rows_snapshot(db):
            if wanted and r["id"] not in wanted:
                continue
            value, full = _value(r["available"], r["capacity"], sign.full_text)
            out["rows"].append({"id": r["id"], "name": r["name"], "free": r["available"], "capacity": r["capacity"],
                                "full": full, "text": value})
            out["lines"].append(line(r["name"], value, w))
    if sign.show_offices:
        wanted = set(sign.office_ids or [])
        for o in db.query(Office).filter(Office.is_active.is_(True)).order_by(Office.name):
            if wanted and o.id not in wanted:
                continue
            free, total = _office_free(db, o)
            value, full = _value(free, total, sign.full_text)
            out["offices"].append({"id": o.id, "name": o.name, "free": free, "capacity": total, "full": full, "text": value})
            out["lines"].append(line(o.name, value, w))
    return out


def content_for_token(db: Session, token: str, ip: str | None) -> dict | None:
    """Feed content of the active board with this token (cached), or None."""
    now = time.monotonic()
    with _lock:
        hit = _cache.get(token)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    sign = db.query(DisplaySign).filter(DisplaySign.token == token, DisplaySign.is_active.is_(True)).first()
    if sign is None:
        return None
    data = build(db, sign)
    seen = sign.last_seen_at
    if seen is None or (utcnow() - seen).total_seconds() > SEEN_WRITE_SECONDS or sign.last_seen_ip != ip:
        sign.last_seen_at, sign.last_seen_ip = utcnow(), ip
        db.commit()
    with _lock:
        _cache[token] = (now, data)
    return data


def forget(token: str | None = None):
    """Drop cached content (after a board's settings change)."""
    with _lock:
        if token is None:
            _cache.clear()
        else:
            _cache.pop(token, None)
