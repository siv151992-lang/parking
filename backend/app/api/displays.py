"""LED boards / TVs outside the car park.

Administration (occupancy.manage) and the public feeds a board's controller reads:
  GET /api/display/<token>.txt   plain text, one line per item: for ESP32 / Arduino / serial controllers
  GET /api/display/<token>.json  structured data: for programmable controllers
  GET /display/<token>           full-screen page (refreshes itself): for LED players and TVs that show a URL
The token is the board's only secret. The feeds show only free-space counts.
"""
import secrets
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import client_ip, require
from ..models import DisplaySign
from ..services import displays
from ..services.audit import audit
from ..services.timeutil import facility_tz, utcnow

router = APIRouter(tags=["LED displays"])
FEED_HEADERS = {"Cache-Control": "no-store", "Access-Control-Allow-Origin": "*"}


class SignIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    title: str = Field("PARKING", max_length=32)
    show_total: bool = True
    show_rows: bool = True
    show_offices: bool = False
    row_ids: list[int] = Field(default_factory=list, max_length=200)
    office_ids: list[int] = Field(default_factory=list, max_length=200)
    full_text: str = Field("FULL", min_length=1, max_length=16)
    line_width: int = Field(16, ge=8, le=64)
    is_active: bool = True


class SignUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=64)
    title: str | None = Field(None, max_length=32)
    show_total: bool | None = None
    show_rows: bool | None = None
    show_offices: bool | None = None
    row_ids: list[int] | None = Field(None, max_length=200)
    office_ids: list[int] | None = Field(None, max_length=200)
    full_text: str | None = Field(None, min_length=1, max_length=16)
    line_width: int | None = Field(None, ge=8, le=64)
    is_active: bool | None = None


def sign_out(s: DisplaySign) -> dict:
    return {
        "id": s.id, "name": s.name, "token": s.token, "title": s.title, "show_total": s.show_total,
        "show_rows": s.show_rows, "show_offices": s.show_offices, "row_ids": s.row_ids or [],
        "office_ids": s.office_ids or [], "full_text": s.full_text, "line_width": s.line_width,
        "is_active": s.is_active, "last_seen_at": s.last_seen_at, "last_seen_ip": s.last_seen_ip,
        "feeds": {"text": f"/api/display/{s.token}.txt", "json": f"/api/display/{s.token}.json", "page": f"/display/{s.token}"},
    }


def _get(db: Session, sid: int) -> DisplaySign:
    s = db.get(DisplaySign, sid)
    if s is None:
        raise HTTPException(404, "Display not found")
    return s


# ------------------------------------------------------------- administration
@router.get("/api/display-signs")
def list_signs(db: Session = Depends(get_db), _=Depends(require("occupancy.view"))):
    return [sign_out(s) for s in db.query(DisplaySign).order_by(DisplaySign.name)]


@router.post("/api/display-signs", status_code=201)
def create_sign(body: SignIn, request: Request, db: Session = Depends(get_db), user=Depends(require("occupancy.manage"))):
    if db.query(DisplaySign).filter(func.lower(DisplaySign.name) == body.name.strip().lower()).first():
        raise HTTPException(409, "A display with this name already exists")
    s = DisplaySign(**{**body.model_dump(), "name": body.name.strip()}, token=secrets.token_urlsafe(16))
    db.add(s)
    db.flush()
    audit(db, user, "CREATE_DISPLAY", "display", s.id, {"name": s.name}, client_ip(request))
    db.commit()
    return sign_out(s)


@router.put("/api/display-signs/{sid}")
def update_sign(sid: int, body: SignUpdate, request: Request, db: Session = Depends(get_db), user=Depends(require("occupancy.manage"))):
    s = _get(db, sid)
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if db.query(DisplaySign).filter(func.lower(DisplaySign.name) == changes["name"].lower(), DisplaySign.id != sid).first():
            raise HTTPException(409, "A display with this name already exists")
    for k, v in changes.items():
        setattr(s, k, v)
    audit(db, user, "UPDATE_DISPLAY", "display", sid, changes, client_ip(request))
    db.commit()
    displays.forget(s.token)
    return sign_out(s)


@router.post("/api/display-signs/{sid}/new-link")
def new_link(sid: int, request: Request, db: Session = Depends(get_db), user=Depends(require("occupancy.manage"))):
    """Issue a new secret link (the old one stops working at once)."""
    s = _get(db, sid)
    displays.forget(s.token)
    s.token = secrets.token_urlsafe(16)
    audit(db, user, "NEW_DISPLAY_LINK", "display", sid, {"name": s.name}, client_ip(request))
    db.commit()
    return sign_out(s)


@router.delete("/api/display-signs/{sid}", status_code=204)
def delete_sign(sid: int, request: Request, db: Session = Depends(get_db), user=Depends(require("occupancy.manage"))):
    s = _get(db, sid)
    displays.forget(s.token)
    audit(db, user, "DELETE_DISPLAY", "display", sid, {"name": s.name}, client_ip(request))
    db.delete(s)
    db.commit()


@router.get("/api/display-signs/{sid}/preview")
def preview(sid: int, db: Session = Depends(get_db), _=Depends(require("occupancy.view"))):
    """What the board shows now (does not count as the board being seen)."""
    return displays.build(db, _get(db, sid))


# ---------------------------------------------------------------- public feeds
def _content(db: Session, token: str, request: Request) -> dict:
    data = displays.content_for_token(db, token, client_ip(request))
    if data is None:
        raise HTTPException(404, "Unknown display")
    return data


@router.get("/api/display/{token}.json")
def feed_json(token: str, request: Request, db: Session = Depends(get_db)):
    return JSONResponse(_content(db, token, request), headers=FEED_HEADERS)


@router.get("/api/display/{token}.txt", response_class=PlainTextResponse)
def feed_text(token: str, request: Request, db: Session = Depends(get_db)):
    return PlainTextResponse("\n".join(_content(db, token, request)["lines"]) + "\n", headers=FEED_HEADERS)


@router.get("/display/{token}", response_class=HTMLResponse, include_in_schema=False)
def feed_page(token: str, request: Request, db: Session = Depends(get_db)):
    """Full-screen board page: refreshes itself every 10 s, no JavaScript (works on simple LED players)."""
    data = _content(db, token, request)
    items = []
    if data["total"]:
        items.append(("FREE SPACES", data["total"]["text"], data["total"]["full"], True))
    items += [(x["name"], x["text"], x["full"], False) for x in data["rows"] + data["offices"]]
    cells = "".join(
        f'<div class="item{" big" if big else ""}"><span class="label">{escape(displays.led_text(label))}</span>'
        f'<span class="value{" full" if full else ""}">{escape(value)}</span></div>'
        for label, value, full, big in items)
    stamp = escape(utcnow().astimezone(facility_tz(db)).strftime("%H:%M"))
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="10"><title>{escape(data["title"] or "Parking")}</title>
<style>
html,body{{margin:0;height:100%;background:#000;color:#ffb000;font-family:"Arial Narrow",Arial,sans-serif;overflow:hidden}}
body{{display:flex;flex-direction:column}}
h1{{margin:0;padding:1.5vh 3vw;font-size:7vh;letter-spacing:.3vw;color:#fff;border-bottom:.4vh solid #333}}
main{{flex:1;display:grid;grid-template-columns:repeat(auto-fit,minmax(38vw,1fr));align-content:center;gap:1vh 4vw;padding:2vh 3vw}}
.item{{display:flex;justify-content:space-between;align-items:baseline;font-size:9vh;font-weight:700;white-space:nowrap}}
.item.big{{grid-column:1/-1;font-size:14vh}}
.label{{overflow:hidden;text-overflow:ellipsis;margin-right:2vw}}
.value{{color:#00e05a}}.value.full{{color:#ff2a2a}}
footer{{font-size:2.4vh;color:#555;padding:0 3vw 1vh;text-align:right}}
</style></head><body><h1>{escape(data["title"] or "PARKING")}</h1><main>{cells}</main><footer>{stamp}</footer></body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})
