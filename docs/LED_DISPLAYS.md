# LED display boards

Show free spaces on LED boards outside the car park: total free spaces, free spaces per row, and free booking slots per office. Boards update every 10 seconds and show the board's "full" text (default **FULL**) when a row or the car park has no space.

## 1. Add the board in the console

**Setup → LED Displays → Add display.** Choose:

* **Top line**: e.g. `PARKING`.
* **Show on the board**: total free spaces, free spaces per row (all rows or the ones you tick), free booking slots per office.
* **Text when full**: e.g. `FULL`.

Each display gets three links. Each link contains a secret code: anyone with the link can see the counts (only counts: no plates, names or bookings), and nobody can change anything through it. **New secret link** (circular-arrows button) makes a new one; the old link stops working at once.

**Important:** open the console with the server's **network address**, not `localhost`, before copying a link, e.g. `http://192.168.1.20:8000`. `start.bat` prints that address ("Other devices"). The board must be on the same network as the server (or be able to reach it), and port **8000** must be open on the server's firewall.

The card shows **Online** while the board reads its link, and when it was last seen.

## 2. Connect the board: choose by the board's controller

| Your board | Use | How |
|---|---|---|
| **Full-colour LED board / LED wall with a sending card** (Novastar, Colorlight, Linsn …), driven by a PC or Android box over HDMI | **Web page** link | Open the link full-screen in the box's browser (Chrome: `--kiosk <link>`; Android: a kiosk-browser app). The page refreshes itself every 10 s and needs no login or JavaScript. |
| **LED board whose controller can show a web page / URL** (many Huidu and other Wi-Fi/4G controllers have a "web page" or "HTML" program) | **Web page** link | Add a web-page program in the controller's software with the link, refresh 10 s. |
| **P10 (32 × 16) single-colour panels with an ESP32** | **Text** link | Flash `firmware/led-board-esp32/led-board-esp32.ino` (below). |
| **Programmable controller / PLC / your own software** | **JSON** or **Text** link | Read the link every 5–10 s over HTTP. |
| **TV / monitor at the entrance** | **Web page** link | Smart-TV browser, or a mini PC / Raspberry Pi in kiosk mode. |

A controller that can only show text sent from its own Windows software (and cannot read a URL) needs that brand's protocol. Tell us the brand and model.

### The feeds

`GET /display/<code>`: full-screen page (amber names, green numbers, red **FULL**), refreshes every 10 s.

`GET /api/display/<code>.txt`: plain text, one line per item, name on the left and number on the right, padded to *Characters per line*:

```
PARKING
FREE          23
ROW A         12
ROW B       FULL
HEAD OFFICE    9
```

`GET /api/display/<code>.json`:

```json
{"title": "PARKING", "updated_at": "…",
 "total": {"free": 23, "capacity": 70, "full": false, "text": "23"},
 "rows": [{"id": 1, "name": "Row A", "free": 12, "capacity": 40, "full": false, "text": "12"}],
 "offices": [{"id": 1, "name": "Head Office", "free": 9, "capacity": 36, "full": false, "text": "9"}],
 "lines": ["PARKING", "FREE          23", "…"]}
```

An unknown, deleted or switched-off display answers **404**. Answers are cached for 3 seconds, so many boards reading often do not load the server.

## 3. ESP32 + P10 panels

`firmware/led-board-esp32/led-board-esp32.ino` reads the text link over Wi-Fi every 10 seconds and scrolls each line across the panels.

1. Arduino IDE → Boards Manager → **esp32** (Espressif). Library: **DMD32** (github.com/Qudor-Engineer/DMD32).
2. In the sketch set `WIFI_SSID`, `WIFI_PASSWORD`, `FEED_URL` (the Text link) and `PANELS_ACROSS` / `PANELS_DOWN`.
3. Wire the HUB12 connector as written at the top of the sketch. Power the panels from their own 5 V supply (about 2 A per panel) with GND joined to the ESP32.
4. Board "ESP32 Dev Module" → Upload. The serial monitor (115200) shows errors such as `Feed answered HTTP 404` (wrong link, display off, or a new link was made).

If the server cannot be reached the board keeps the last numbers for 2 minutes, then shows `PARKING --`, so drivers are never shown old counts as current.

The sketch has not been compiled or tried on hardware by us; pin numbers differ between DMD32 versions (see `DMD32.h`).

## Where the numbers come from

* **Total free** and **per row**: the cameras' vehicle counts (Parking Spaces), the same numbers as the Dashboard.
* **Per office**: bookable slots (not visitor slots) that are free right now: not booked, not occupied, not out of service.

Keep the counts right with **Parking Spaces → Reconcile** if a camera missed vehicles.
