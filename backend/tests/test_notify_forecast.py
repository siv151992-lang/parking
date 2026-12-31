"""Alerts by email / Telegram, and the forecast of when the car park is full."""
import socketserver
import threading
import time as clock
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.config import settings
from app.models import (AlertType, EntryTransaction, ExitTransaction, ParkingCapacity, ParkingSession, Severity)
from app.services import forecast, notify, settings_store
from app.services.alerts import create_alert

from .conftest import login

TZ = ZoneInfo("Asia/Kolkata")


class SmtpHandler(socketserver.StreamRequestHandler):
    """Just enough SMTP to receive a message."""
    def handle(self):
        def say(s):
            self.wfile.write((s + "\r\n").encode())
        say("220 test")
        while line := self.rfile.readline():
            cmd = line.decode().strip().upper()
            if cmd == "DATA":
                say("354 go")
                data = b""
                while (x := self.rfile.readline()) != b".\r\n":
                    data += x
                self.server.mails.append(data.decode())
                say("250 ok")
            elif cmd == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")


@pytest.fixture
def smtp(monkeypatch):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), SmtpHandler)
    srv.mails = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for k, v in {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": srv.server_address[1], "SMTP_STARTTLS": False,
                 "SMTP_FROM": "parking@corp.com"}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(notify, "BATCH_SECONDS", 0.3)
    yield srv
    srv.shutdown()


def test_alerts_are_mailed_after_commit_only(db, smtp):
    settings_store.update(db, {"notify_enabled": True, "notify_email_to": "guard@corp.com, boss@corp.com"})
    db.commit()
    settings_store.invalidate()
    create_alert(db, AlertType.CAPACITY_FULL, Severity.CRITICAL, "Rolled back")
    db.rollback()
    create_alert(db, AlertType.CAPACITY_FULL, Severity.CRITICAL, "Car park is FULL", "300/300")
    create_alert(db, AlertType.CAMERA_OFFLINE, Severity.CRITICAL, "Gate 1 offline")
    create_alert(db, AlertType.OCR_FAILED, Severity.WARNING, "Not important enough")
    create_alert(db, AlertType.CAPACITY_FULL, Severity.CRITICAL, "Simulated", is_simulated=True)
    db.commit()
    end = clock.monotonic() + 8
    while not smtp.mails and clock.monotonic() < end:
        clock.sleep(0.05)
    assert len(smtp.mails) == 1  # one message for both
    m = smtp.mails[0]
    assert "2 parking alerts" in m and "Car park is FULL" in m and "Gate 1 offline" in m and "guard@corp.com" in m
    assert "Rolled back" not in m and "Not important" not in m and "Simulated" not in m


def test_test_button_and_validation(client, db, smtp):
    h = login(client)
    assert client.put("/api/settings", headers=h, json={"notify_min_severity": "LOUD"}).status_code == 400
    assert client.put("/api/settings", headers=h, json={"notify_min_severity": "warning", "notify_email_to": "a@b.co"}).status_code == 200
    r = client.post("/api/settings/notifications/test", headers=h).json()
    assert r["email"] == "sent" and r["telegram"].startswith("off") and len(smtp.mails) == 1


def test_telegram_error_does_not_leak_the_token(client, monkeypatch):
    import urllib.error
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "123:SECRET")

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, req.full_url, {}, None)
    monkeypatch.setattr(notify.urllib.request, "urlopen", refuse)
    h = login(client)
    client.put("/api/settings", headers=h, json={"notify_telegram_chat_ids": "42"})
    r = client.post("/api/settings/notifications/test", headers=h).json()
    assert "401" in r["telegram"] and "SECRET" not in str(r)


# ------------------------------------------------------------- forecast
def add_history(db, today, days):
    """Every day: 80 vehicles in between 08:00 and 10:00, all out between 17:00 and 19:00."""
    for d in days:
        day = today - timedelta(days=d)
        for i in range(80):
            t_in, t_out = (datetime.combine(day, time(h), tzinfo=TZ) + timedelta(minutes=i * 1.5) for h in (8, 17))
            ses = ParkingSession(plate_number=f"T{i}", vehicle_type="CAR", category="CAR", status="CLOSED",
                                 entry_time=t_in, exit_time=t_out)
            db.add(ses)
            db.flush()
            common = {"session_id": ses.id, "plate_number": f"T{i}", "vehicle_type": "CAR", "confidence": 1, "source": "ANPR"}
            db.add(EntryTransaction(**common, category="CAR", timestamp=t_in, status="VALID"))
            db.add(ExitTransaction(**common, timestamp=t_out, status="MATCHED"))
    db.commit()


def set_now(db, today, inside, capacity):
    for c in db.query(ParkingCapacity):
        c.total_capacity = capacity if c.category == "CAR" else 0
    for i in range(inside):
        db.add(ParkingSession(plate_number=f"IN{i}", vehicle_type="CAR", category="CAR", status="ACTIVE",
                              entry_time=datetime.combine(today, time(7), tzinfo=TZ)))
    db.commit()


def test_forecast_finds_when_it_is_full(db):
    today = datetime(2026, 12, 30, tzinfo=TZ).date()
    add_history(db, today, [7, 14, 21, 28])
    set_now(db, today, inside=20, capacity=60)
    f = forecast.forecast(db, datetime.combine(today, time(7, 30), tzinfo=TZ))
    # 20 inside + 40 more at 40 per hour from 08:00 -> about 09:00
    assert f["ready"] and f["days_used"] == 4 and f["basis"] == "Wednesdays"
    assert abs((f["full_at"] - datetime.combine(today, time(9), tzinfo=TZ)).total_seconds()) <= 15 * 60
    assert max(p["vehicles"] for p in f["points"]) == 60 and f["points"][-1]["vehicles"] < 5


def test_forecast_not_full_and_not_enough_history(db):
    today = datetime(2026, 12, 30, tzinfo=TZ).date()
    set_now(db, today, inside=5, capacity=200)
    now = datetime.combine(today, time(7, 30), tzinfo=TZ)
    f = forecast.forecast(db, now)
    assert not f["ready"] and f["points"] == []
    add_history(db, today, [1, 2, 7])
    forecast.invalidate()
    f = forecast.forecast(db, now)
    assert f["ready"] and f["basis"] == "working days" and f["full_at"] is None
    assert 80 <= f["peak"]["vehicles"] <= 86


def test_smoothing_keeps_the_total():
    v = [0.0] * 10 + [8.0] + [0.0] * 10
    s = forecast.smooth(v)
    assert sum(s) == 8 and s[9:12] == [2, 4, 2]


def test_forecast_endpoint(client):
    r = client.get("/api/dashboard/forecast", headers=login(client))
    assert r.status_code == 200 and r.json()["ready"] is False
