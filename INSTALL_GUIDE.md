# Smart Parking: step-by-step installation guide (Windows)

This guide installs the parking system on one Windows PC in the office. That PC runs the system; every other device (phones, the guard's PC, LED boards, gate controllers) opens it over the office network.

---

## What you need

| Item | Requirement |
|---|---|
| PC | Windows 10 or 11, 64-bit, that stays switched on |
| Memory | 8 GB RAM minimum, **16 GB recommended** (plate reading uses a lot) |
| Disk | 20 GB free |
| Internet | Needed for the first installation (it downloads about 2–3 GB) and for updates |
| Network | The PC, the cameras and the LED boards / gates on the same office network |
| Cameras | IP cameras with RTSP (Hikvision, Dahua, Uniview, CP Plus, …): IP address, username and password |

---

## Step 1: Install Docker Desktop (one time)

1. Download **Docker Desktop for Windows** from <https://www.docker.com/products/docker-desktop/>.
2. Run the installer and keep **"Use WSL 2"** ticked.
3. Restart the PC when asked.
4. Open **Docker Desktop**, accept the terms, and wait until the bottom-left says **Engine running**. You can skip the sign-in.
5. In Docker Desktop: **Settings → General → tick "Start Docker Desktop when you sign in to your computer"**. After a restart or power cut the parking system then comes back by itself.

> If Docker says **"WSL needs updating"** or **"Virtualization is not enabled"**: open *Command Prompt as administrator*, run `wsl --update`, and restart. If it still fails, switch on *Virtualization* (Intel VT-x / AMD-V) in the PC's BIOS.

---

## Step 2: Put the project on the PC

Choose **one** way.

### Way A: the zip file (simplest)

1. Copy **parking.zip** to the PC.
2. Right-click it → **Extract All…** → extract to **`C:\Users\<your name>\`**.
    You now have the folder **`C:\Users\<your name>\parking`**.

> Do **not** put it in `C:\Windows\System32` or `C:\Program Files`: Windows blocks changes there.
> With the zip, `update.bat` cannot download updates. To update, get a new zip (see Step 11).

### Way B: with Git (gets updates with one click)

1. Install **Git** from <https://git-scm.com/download/win> (keep the default options).
2. Open **Command Prompt** (not as administrator) and run:

```bash
cd %USERPROFILE%
```

```bash
git clone https://github.com/siv151992-lang/parking.git
```

You now have the folder **`C:\Users\<your name>\parking`**.

---

## Step 3: Start it (first time: 20–40 minutes)

1. Open the **parking** folder.
2. Double-click **`start.bat`**. If Windows shows *"Windows protected your PC"*, click **More info → Run anyway**.
3. A black window shows the progress. The first time, it:
    * creates the settings file **`.env`** with a random secret key, and switches number plate reading on;
    * downloads and builds everything, including the plate-reading engine (about 2–3 GB). **This takes 20–40 minutes.**
    * If a download stops (slow internet), it tries again up to 3 times; finished downloads are kept. If it still fails, just double-click `start.bat` again.
4. When it is ready, the browser opens **<http://localhost:8000>** and the window shows:

```
Smart Parking is running:  http://localhost:8000
Other devices (LED boards, phones): http://192.168.x.x:8000
```

**Write down the "Other devices" address.** Phones, the guard's PC, LED boards and gate controllers use it.

Later starts take a few seconds.

---

## Step 4: First login

1. Log in with **`admin`** / **`Admin@123`**.
2. You must choose your own password straight away (at least 8 characters, with an upper-case letter, a lower-case letter and a digit). **Keep it safe**: this first account is the owner (Super Admin) and cannot be removed or downgraded by anyone.

---

## Step 5: Basic settings

**Settings → Processing rules**, then **Save settings** at the top:

| Setting | Set it to |
|---|---|
| facility name | Your office name (shown on reports, tickets and alerts) |
| timezone | `Asia/Kolkata` (default) or your time zone |
| parking reminder hours | `24, 48` (default): reminder when a vehicle has been parked 24 h and 48 h |

---

## Step 6: Parking spaces

1. **Parking Spaces**: set the total **capacity** (e.g. 60 cars, 40 two-wheelers).
2. Optional: **Add row** for each row or area you want counted separately (e.g. *Row A*, 20 spaces). The Dashboard then shows the free spaces of each row.

---

## Step 7: Cameras

1. **Cameras → Add camera**:
    * **Name**: e.g. *Main gate in*
    * **Camera position**: *Main gate · vehicles coming in* (or *going out*, or a row)
    * **IP address**, **username**, **password** of the camera
    * **Save**. The video address is found automatically.
2. Many cameras: **Cameras → Add many** and paste from Excel (Name, Position, IP address, Username, Password).
3. **Live Cameras** shows the video. Drive a car past: the plate should appear under **Vehicles In / Out**.

> If **Live Cameras** says *"Plate reading is off"*: double-click **`enable-plate-reading.bat`** (one-time download, 20–40 minutes).
> If it says *"stream path does not exist"*: check the camera's RTSP setting, or enter the full RTSP address in the camera form.

**Register your staff vehicles** (**Vehicle History → Registered vehicles → Register vehicle**): the plate, the owner's name, and the RFID card number if you use cards. Registered vehicles open the barrier automatically (Step 9).

---

## Step 8: Users

**Users → Add user** for each person:

| Role | For |
|---|---|
| Parking Manager | Office admin / facility manager |
| Security Operator | Guards: live cameras, manual entry / exit, opening the barrier |
| Report Viewer | Read-only: dashboard and reports (management) |

Guards can use a phone or a tablet: open the "Other devices" address from Step 3 in the browser.

---

## Step 9 (optional): Barrier gates and RFID

1. **Setup → Gates & RFID → Add gate**: name, entry or exit, the plate camera at that barrier, and when it opens (*Registered vehicles*, *Every counted vehicle*, or *Only by hand*).
2. The gate card shows two links. Put them in the gate controller: `firmware/gate-esp32-rfid/gate-esp32-rfid.ino` for an ESP32 with a relay (and an optional RC522 card reader).
3. The card shows **Online** when the controller is connected.

Details and wiring: `docs/GATES_RFID.md`. The ESP32 program has not been tested on real hardware: check the pins and the relay first.

---

## Step 10 (optional): LED board, email and Telegram alerts

### LED board outside the car park

**Setup → LED Displays → Add display**, choose what it shows (total free, per row), and put its link in the board (web page link for LED players / TVs, text link for an ESP32 with P10 panels). See `docs/LED_DISPLAYS.md`.
Open the console with the "Other devices" address (not `localhost`) before copying the links.

### Reminders and alerts by email or Telegram

1. Open the file **`.env`** in the parking folder with **Notepad** and add your mail server and / or Telegram bot, for example:

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=parking@yourcompany.com
SMTP_PASSWORD=your-app-password
SMTP_FROM=parking@yourcompany.com
TELEGRAM_BOT_TOKEN=123456:ABC...
```

Save it as a normal text file (*File → Save*; never choose "Unicode" encoding).

2. Double-click **`start.bat`** to apply it.
3. **Settings**: tick **notify enabled**, fill **notify email to** (addresses) and / or **notify telegram chat ids**, **Save settings**, then **Send test** under *Alerts by email and Telegram*.

The 24 h / 48 h parking reminders are always sent there once notifications are on.

---

## Step 11: Daily use and updates

| To | Do |
|---|---|
| Open the system | <http://localhost:8000> on the PC, or the "Other devices" address elsewhere |
| Stop it | `stop.bat` (data is kept) |
| Start it again | `start.bat` (or restart the PC: it starts with Docker Desktop) |
| Update (Way B, Git) | `update.bat` |
| Set a forgotten password | `reset-admin-password.bat` (for another account: run it from Command Prompt as `reset-admin-password.bat username`) |
| Update (Way A, zip) | Stop it, extract the new zip **over** the same folder (keep your `.env`), then `start.bat` |

Your data (vehicles, history, settings) is stored inside Docker and is kept through stops, restarts and updates. **Do not** run `docker compose down -v`: that deletes it.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `start.bat`: *"Docker Desktop is not installed"* | Do Step 1 |
| *"Docker Desktop did not start"* | Open Docker Desktop by hand, wait for *Engine running*, run `start.bat` again |
| Build stops with a download / timeout error | Run `start.bat` again: it continues where it stopped |
| *"The app did not answer"* | The window shows the log. Send a screenshot of it |
| Error about `.env` / strange characters | Delete `.env` and run `start.bat` again (it makes a new one; add your email / Telegram lines again) |
| Phones / LED boards cannot open the address | Same network? Windows Firewall: allow port **8000** (Windows Defender Firewall → Advanced settings → Inbound Rules → New Rule → Port → TCP 8000 → Allow) |
| Camera: *"Could not connect"* | Check the IP, username and password in the camera's own web page; make sure RTSP is on |
| Forgot the admin password | On the parking PC (while it runs), double-click **`reset-admin-password.bat`** and type a new password. Your data is kept |

For anything else, send a screenshot of the message.
