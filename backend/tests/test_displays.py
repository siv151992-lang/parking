"""LED boards outside the car park: admin API and the public feeds."""
from app.services import displays

from .conftest import login


def make_sign(client, h, **kw):
    r = client.post("/api/display-signs", headers=h, json={"name": "Main gate board", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_text_json_and_page_feeds(client, db):
    h = login(client)
    client.post("/api/rows", headers=h, json={"name": "Row A", "capacity": 2})
    client.post("/api/rows", headers=h, json={"name": "Row B", "capacity": 0})
    s = make_sign(client, h, title="Parking", line_width=16)
    assert len(s["token"]) >= 20 and s["feeds"]["text"] == f"/api/display/{s['token']}.txt"

    t = client.get(s["feeds"]["text"])           # no login: the token is the secret
    assert t.status_code == 200 and t.headers["content-type"].startswith("text/plain")
    lines = t.text.splitlines()
    assert lines[0] == "PARKING"
    assert lines[1].startswith("FREE") and all(len(x) <= 16 for x in lines)
    assert any(x.startswith("ROW A") and x.endswith(" 2") for x in lines)
    assert t.headers["cache-control"] == "no-store"

    j = client.get(s["feeds"]["json"]).json()
    assert j["total"]["free"] >= 0 and {r["name"] for r in j["rows"]} >= {"Row A"}
    assert "token" not in j and "plate" not in str(j).lower()

    p = client.get(s["feeds"]["page"])
    assert p.status_code == 200 and "ROW A" in p.text and 'http-equiv="refresh"' in p.text
    from app.services.timeutil import facility_tz, utcnow
    local = utcnow().astimezone(facility_tz(db))
    assert f"<footer>{local:%H:%M}</footer>" in p.text or f"<footer>{local:%H}" in p.text   # facility time, not server time

    # the board was seen
    seen = client.get("/api/display-signs", headers=h).json()[0]
    assert seen["last_seen_at"] is not None


def test_full_text_row_filter_and_offices(client):
    h = login(client)
    a = client.post("/api/rows", headers=h, json={"name": "Row A", "capacity": 1}).json()
    client.post("/api/rows", headers=h, json={"name": "Row B", "capacity": 5})
    o = client.post("/api/offices", headers=h, json={"name": "Head Office", "is_24h": True}).json()
    o = client.post(f"/api/offices/{o['id']}/floors", headers=h, json={"name": "G"}).json()
    o = client.post(f"/api/floors/{o['floors'][0]['id']}/zones", headers=h, json={"name": "A"}).json()
    client.post(f"/api/zones/{o['floors'][0]['zones'][0]['id']}/slots", headers=h, json={"prefix": "A", "count": 3})

    s = make_sign(client, h, show_total=False, row_ids=[a["id"]], show_offices=True, full_text="FULL")
    j = client.get(s["feeds"]["json"]).json()
    assert [r["name"] for r in j["rows"]] == ["Row A"] and j["total"] is None
    assert j["offices"][0]["name"] == "Head Office" and j["offices"][0]["free"] == 3

    # a row with no space left shows the board's "full" text
    client.put(f"/api/display-signs/{s['id']}", headers=h, json={"full_text": "NO SPACE"})
    assert displays._value(0, 1, "NO SPACE") == ("NO SPACE", True)
    assert displays._value(0, 0, "FULL") == ("0", False)     # a row without capacity is not "full"
    assert displays._value(4, 5, "FULL") == ("4", False)


def test_unknown_inactive_and_new_link(client):
    h = login(client)
    s = make_sign(client, h)
    assert client.get("/api/display/nope.txt").status_code == 404
    r = client.post(f"/api/display-signs/{s['id']}/new-link", headers=h).json()
    assert r["token"] != s["token"]
    assert client.get(s["feeds"]["text"]).status_code == 404          # old link stops at once
    assert client.get(r["feeds"]["text"]).status_code == 200
    client.put(f"/api/display-signs/{s['id']}", headers=h, json={"is_active": False})
    assert client.get(r["feeds"]["text"]).status_code == 404
    assert client.post("/api/display-signs", headers=h, json={"name": "main GATE board"}).status_code == 409
    assert client.delete(f"/api/display-signs/{s['id']}", headers=h).status_code == 204


def test_permissions(client, db):
    from app.models import User
    from app.security import hash_password

    db.add(User(username="emp", email="emp@corp.com", role="EMPLOYEE", hashed_password=hash_password("Employee-pw1")))
    db.commit()
    he = login(client, "emp", "Employee-pw1")
    assert client.get("/api/display-signs", headers=he).status_code == 403
    assert client.post("/api/display-signs", headers=he, json={"name": "x"}).status_code == 403


def test_line_layout():
    assert displays.line("Row A", "12", 16) == "ROW A         12"
    assert len(displays.line("A very long office name", "FULL", 16)) == 16
    assert displays.led_text("Bâtiment Été") == "BATIMENT ETE"
