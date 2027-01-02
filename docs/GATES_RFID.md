# Barrier gates, RFID cards and digital tickets

## Barrier gates

**Setup → Gates & RFID → Add gate**, one per barrier that has a controller.

| Field | Meaning |
|---|---|
| Direction | Entry or exit barrier |
| Plate camera at this barrier | The ANPR camera that watches this lane (optional) |
| Opens automatically for | **Registered vehicles**: employees' vehicles, vehicles marked *Reserved*, vehicles with an RFID card. **Every counted vehicle** (not blacklisted): usual for exits. **Only by hand**. |
| RFID cards | A known card opens the gate and counts the vehicle in / out |
| Barrier up for | Servo barriers: how long it stays up |

Rules that always apply:

* **Blacklisted** vehicles never open a gate (a card of a blacklisted vehicle raises a critical alert).
* **Simulated** cameras never move a real barrier.
* A vehicle the camera cannot read, or a visitor, waits for the guard: **Open <gate>** buttons are on **Live Cameras**, **Vehicles In / Out** and the Gates page. Every manual opening is in the audit log with who opened it.
* An open command the controller has not collected within **15 seconds** is dropped, so a barrier never lifts for a car that has already gone.
* If the controller loses the server, the barrier stays **down**: use the barrier's own key / button for emergencies, as before.

The gate card shows **Online** while its controller polls, and when and why it last opened.

## The controller (ESP32)

`firmware/gate-esp32-rfid/gate-esp32-rfid.ino`: ESP32 + relay (wired to the barrier's "open" input like its push button) or a servo (model barrier), plus an optional RC522 RFID reader. Wiring, libraries and settings are at the top of the file. Put in the gate's two links from the Gates page (copy them while the console is opened with the server's network address, not `localhost`).

Not compiled or tested on hardware by us: check the pins and the relay's active level.

### Controller API (any controller can use it)

The token in the link is the controller's only secret; **New secret link** replaces it.

```
GET  /api/gate/<token>/poll          about every second
  -> {"open": true, "pulse_ms": 5000, "reason": "MH12AB1234: registered vehicle"}
POST /api/gate/<token>/rfid   {"tag": "04A31F9C"}
  -> {"open": true, "plate": "MH12AB1234", "status": "ENTRY_CREATED", "message": "Welcome MH12AB1234"}
  -> {"open": false, "message": "Unknown card"}
```

An unknown, deleted or switched-off gate answers **404**.

## RFID cards

**Vehicle History → Registered vehicles → edit** (or Register vehicle) → **RFID card number**. Card numbers are stored without spaces or colons in capitals (`04:a3 1f-9c` = `04A31F9C`); one card per vehicle. An unknown card at a gate raises an alert with its number, so you can link it.

A card read is counted like a camera read (source **RFID**, shown in Vehicles In / Out); if the gate's camera also reads the plate within its cooldown, the vehicle is counted once.

## Digital parking ticket

**Vehicles In / Out → Ticket** on an entry: a link and QR code the driver opens on their phone. The page shows the vehicle, entry time and gate, and the time parked (updated every minute while inside; final times after the exit). No login; the link is the secret and shows nothing else. There is no charge: this system does not bill.
