@echo off
rem ============================================================
rem  restore-all.ps1 ka wrapper - sab databases restore karta hai
rem  (db-dumps\*.dump se). PostgreSQL 16 chal raha hona chahiye.
rem ============================================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restore-all.ps1"
pause
