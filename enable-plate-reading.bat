@echo off
rem ============================================================
rem  Smart Parking - turn on number plate reading (double-click)
rem  Sets WITH_AI=true in .env and rebuilds. The first build downloads
rem  the plate-reading engine (about 1-2 GB) and takes 20-40 minutes.
rem ============================================================
setlocal
cd /d "%~dp0"
echo.
echo  Turning on number plate reading...
powershell -NoProfile -Command "$p='.env'; $l=@(); if(Test-Path $p){ $l=@(Get-Content $p | Where-Object { $_ -notmatch '^\s*WITH_AI\s*=' }) }; $l+='WITH_AI=true'; Set-Content -Path $p -Encoding ascii -Value $l"
if errorlevel 1 (
  echo  Could not update .env. Close any program that has it open and try again.
  pause
  exit /b 1
)
echo  Done: .env now has WITH_AI=true
echo  Rebuilding. The first time this downloads the engine and takes 20-40 minutes.
echo  If a download stops, just run this file again: finished downloads are kept.
echo.
call start.bat
