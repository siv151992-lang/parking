@echo off
rem Smart Parking - set a new password for the admin (owner) account, e.g. when it is forgotten.
rem Run it on the PC where Smart Parking runs. For another account: reset-admin-password.bat username
cd /d "%~dp0"
echo.
echo  Set a new password (at least 8 characters, with upper-case, lower-case letters and a digit).
echo  The typing is not shown on the screen.
echo.
docker compose exec app python -m app.reset_password %*
pause
