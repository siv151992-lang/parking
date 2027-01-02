"""Alerts outside the dashboard: email (SMTP) and Telegram.

Alerts are queued after their transaction commits (see events.py) and sent by one background
thread, so a slow mail server never delays vehicle counting. Alerts that arrive within a few
seconds of each other go out as one message. Server and token come from .env; who receives
what is chosen on the Settings page.
"""
import json
import logging
import queue
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.request
from email.message import EmailMessage

from ..config import settings
from . import settings_store

log = logging.getLogger("notify")

RANK = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}
BATCH_SECONDS = 3.0
MAX_IN_MESSAGE = 20
ATTEMPTS = 3

_queue: queue.Queue = queue.Queue(maxsize=1000)
_thread: threading.Thread | None = None
_start_lock = threading.Lock()
last_result: dict = {"email": None, "telegram": None}


def split_list(value: str) -> list[str]:
    return [x.strip() for x in (value or "").replace(";", ",").split(",") if x.strip()]


def status() -> dict:
    return {"email_configured": bool(settings.SMTP_HOST), "telegram_configured": bool(settings.TELEGRAM_BOT_TOKEN),
            "last_result": dict(last_result)}


# ------------------------------------------------------------- channels
def send_email(to: list[str], subject: str, body: str):
    if not settings.SMTP_HOST:
        raise RuntimeError("SMTP_HOST is not set in .env")
    msg = EmailMessage()
    msg["Subject"] = " ".join(subject.split())[:200]
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USERNAME
    msg["To"] = ", ".join(to)
    msg.set_content(body)
    tls = ssl.create_default_context()
    if settings.SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15, context=tls)
    else:
        server = smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15)
    with server:
        if settings.SMTP_PORT != 465 and settings.SMTP_STARTTLS:
            server.starttls(context=tls)
        if settings.SMTP_USERNAME:
            server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
        server.send_message(msg)


def send_telegram(chat_ids: list[str], text: str):
    if not settings.TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set in .env")
    for chat in chat_ids:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
            json.dumps({"chat_id": chat, "text": text[:4000]}).encode(), {"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=15).close()
        except urllib.error.HTTPError as e:  # the message must never contain the URL: it holds the token
            raise RuntimeError(f"Telegram refused the message for chat {chat} (HTTP {e.code})") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise RuntimeError(f"Telegram cannot be reached ({type(e).__name__})") from None


def _deliver(channel: str, fn, *args, attempts: int = ATTEMPTS) -> str | None:
    """Try a few times; returns the error text, or None when it was sent."""
    error = None
    for i in range(attempts):
        try:
            fn(*args)
            last_result[channel] = "sent"
            return None
        except Exception as e:  # noqa: BLE001 - reported on the Settings page
            error = str(e) or type(e).__name__
            if i + 1 < attempts:
                time.sleep(2 * (i + 1))
    last_result[channel] = f"failed: {error}"
    log.warning("%s notification failed: %s", channel, error)
    return error


# ---------------------------------------------------------------- queue
def _put(item):
    global _thread
    try:
        _queue.put_nowait(item)
    except queue.Full:
        log.warning("notification queue is full: message dropped")
        return
    with _start_lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_run, daemon=True, name="notify")
            _thread.start()


def on_alert(alert: dict):
    """Called for every committed alert; does nothing unless a channel is set up."""
    if settings.SMTP_HOST or settings.TELEGRAM_BOT_TOKEN:
        _put(("alert", alert))


def send_user_email(to: str | None, subject: str, body: str):
    """Message to one person (e.g. a slot from the waiting list). Skipped without a mail server."""
    if to and settings.SMTP_HOST:
        _put(("mail", (to, subject, body)))


def wanted(cfg: dict, alert: dict) -> bool:
    if not cfg["notify_enabled"] or (alert.get("is_simulated") and not cfg["notify_simulated"]):
        return False
    if (alert.get("data") or {}).get("reason") == "long_stay":
        return True  # parking reminders (24 h / 48 h) are always sent, whatever the minimum level
    return RANK.get(alert.get("severity"), 0) >= RANK.get(cfg["notify_min_severity"], 2)


def compose(facility: str, alerts: list[dict]) -> tuple[str, str]:
    subject = alerts[0]["title"] if len(alerts) == 1 else f"{len(alerts)} parking alerts"
    lines = []
    for a in alerts[:MAX_IN_MESSAGE]:
        sim = " (SIMULATED)" if a.get("is_simulated") else ""
        lines.append(f"[{a['severity']}]{sim} {a['title']}\n{a.get('message') or ''}".strip())
    if len(alerts) > MAX_IN_MESSAGE:
        lines.append(f"... and {len(alerts) - MAX_IN_MESSAGE} more on the Alerts page")
    return f"[{facility}] {subject}", "\n\n".join(lines)


def _send_alerts(alerts: list[dict]):
    from ..database import SessionLocal
    with SessionLocal() as db:
        cfg = settings_store.get_all(db)
    alerts = [a for a in alerts if wanted(cfg, a)]
    if not alerts:
        return
    subject, body = compose(cfg["facility_name"], alerts)
    to, chats = split_list(cfg["notify_email_to"]), split_list(cfg["notify_telegram_chat_ids"])
    if to and settings.SMTP_HOST:
        _deliver("email", send_email, to, subject, body)
    if chats and settings.TELEGRAM_BOT_TOKEN:
        _deliver("telegram", send_telegram, chats, f"{subject}\n\n{body}")


def _run():
    while True:
        items = [_queue.get()]
        deadline = time.monotonic() + BATCH_SECONDS
        while (left := deadline - time.monotonic()) > 0:
            try:
                items.append(_queue.get(timeout=left))
            except queue.Empty:
                break
        try:
            alerts = [x for kind, x in items if kind == "alert"]
            if alerts:
                _send_alerts(alerts)
            for kind, x in items:
                if kind == "mail":
                    _deliver("email", send_email, [x[0]], x[1], x[2])
        except Exception:  # keep the thread alive
            log.exception("sending notifications failed")


def send_test(cfg: dict) -> dict:
    """Send a test message now to everyone configured. {channel: "sent" | reason it was not}"""
    text = "Test message from the parking system. Alerts will arrive here."
    to, chats = split_list(cfg["notify_email_to"]), split_list(cfg["notify_telegram_chat_ids"])
    out = {}
    if not settings.SMTP_HOST:
        out["email"] = "off: SMTP_HOST is not set in .env"
    elif not to:
        out["email"] = "off: no address in 'notify email to'"
    else:
        err = _deliver("email", send_email, to, f"[{cfg['facility_name']}] Test", text, attempts=1)
        out["email"] = f"failed: {err}" if err else "sent"
    if not settings.TELEGRAM_BOT_TOKEN:
        out["telegram"] = "off: TELEGRAM_BOT_TOKEN is not set in .env"
    elif not chats:
        out["telegram"] = "off: no chat in 'notify telegram chat ids'"
    else:
        err = _deliver("telegram", send_telegram, chats, text, attempts=1)
        out["telegram"] = f"failed: {err}" if err else "sent"
    return out
