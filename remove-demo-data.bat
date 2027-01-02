@echo off
rem Smart Parking - delete the simulated cameras and everything they recorded.
rem Real cameras, users, offices and bookings are kept.
cd /d "%~dp0"
echo  This deletes the simulated (SIM) cameras and all vehicles they counted.
echo  Demo logins that still have their demo password (manager, operator, viewer, asha, vikram, meera, arjun) are switched off.
echo  Real data is kept. Press Ctrl+C to cancel, or
pause
docker compose exec app python -m app.remove_demo --yes
docker compose restart app
pause
