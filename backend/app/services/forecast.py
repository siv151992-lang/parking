"""When will the car park be full today?

The typical day is learned from the last weeks: for every 15 minutes, the average of
(vehicles in - vehicles out) on the same kind of day. The averages are smoothed with a
[1 2 1]/4 low-pass filter, which removes the random jitter of single days and keeps the
morning and evening rush. The forecast adds those typical changes to the vehicles inside now.
"""
import threading
import time as clock
from collections import defaultdict
from datetime import datetime, time, timedelta

from sqlalchemy.orm import Session

from ..models import EntryStatus, EntryTransaction, ExitStatus, ExitTransaction
from .occupancy import snapshot
from .timeutil import day_bounds, facility_tz, utcnow

STEP = 15  # minutes
SLOTS = 24 * 60 // STEP
WEEKS = 8
MIN_DAYS = 3
_cache: dict = {}
_lock = threading.Lock()


def smooth(values: list[float]) -> list[float]:
    """[1 2 1]/4 low-pass filter; the sum over the day is unchanged."""
    n = len(values)
    return [(values[max(0, i - 1)] + 2 * values[i] + values[min(n - 1, i + 1)]) / 4 for i in range(n)]


def typical_day(db: Session, today) -> tuple[list[float], int, str]:
    """(net change per 15 min, number of days used, which days)."""
    tz = facility_tz(db)
    key = (today, str(tz))
    with _lock:
        hit = _cache.get("v")
        if hit and hit[0] == key and clock.monotonic() - hit[1] < 600:
            return hit[2]
    start, _ = day_bounds(db, today - timedelta(weeks=WEEKS))
    end, _ = day_bounds(db, today)
    net: dict = defaultdict(lambda: [0] * SLOTS)
    days_with_entries = set()

    def add(q, sign):
        for (ts,) in q.yield_per(5000):
            t = ts.astimezone(tz)
            net[t.date()][(t.hour * 60 + t.minute) // STEP] += sign
            if sign > 0:
                days_with_entries.add(t.date())

    add(db.query(EntryTransaction.timestamp).filter(
        EntryTransaction.timestamp >= start, EntryTransaction.timestamp < end,
        EntryTransaction.status == EntryStatus.VALID), 1)
    add(db.query(ExitTransaction.timestamp).filter(
        ExitTransaction.timestamp >= start, ExitTransaction.timestamp < end,
        ExitTransaction.status.in_(ExitStatus.COUNTED)), -1)
    # days without any entry (holidays, system switched off) say nothing about a normal day
    same = [d for d in days_with_entries if d.weekday() == today.weekday()]
    basis = today.strftime("%A") + "s"
    if len(same) < MIN_DAYS:
        weekend = today.weekday() >= 5
        same = [d for d in days_with_entries if (d.weekday() >= 5) == weekend]
        basis = "weekend days" if weekend else "working days"
    avg = [sum(net[d][i] for d in same) / len(same) for i in range(SLOTS)] if same else [0.0] * SLOTS
    result = (smooth(avg), len(same), basis)
    with _lock:
        _cache["v"] = (key, clock.monotonic(), result)
    return result


def forecast(db: Session, now: datetime | None = None) -> dict:
    tz = facility_tz(db)
    local = (now or utcnow()).astimezone(tz)
    occ = snapshot(db)
    capacity, inside = occ["total_capacity"], occ["occupied"]
    net, days, basis = typical_day(db, local.date())
    out = {"ready": days >= MIN_DAYS and capacity > 0, "days_used": days, "days_needed": MIN_DAYS, "basis": basis,
           "capacity": capacity, "inside": inside, "is_full": capacity > 0 and inside >= capacity,
           "full_at": None, "peak": None, "points": []}
    if not out["ready"]:
        return out
    minute = local.hour * 60 + local.minute
    first = minute // STEP
    midnight = datetime.combine(local.date(), time.min, tzinfo=tz)
    level = float(inside)
    points = [{"time": local, "vehicles": inside}]
    for i in range(first, SLOTS):
        share = ((i + 1) * STEP - minute) / STEP if i == first else 1.0  # rest of the current quarter hour
        level = max(0.0, level + net[i] * share)
        at = midnight + timedelta(minutes=(i + 1) * STEP)
        points.append({"time": at, "vehicles": min(capacity, round(level))})
        if out["full_at"] is None and not out["is_full"] and level >= capacity:
            out["full_at"] = at
        level = min(level, float(capacity))  # nobody can park in a full car park
    out["points"] = points
    out["peak"] = max(points, key=lambda p: p["vehicles"])
    return out


def invalidate():
    with _lock:
        _cache.clear()
