@echo off
setlocal
set PG="C:\Program Files\PostgreSQL\16\bin\pg_ctl.exe"
set DATA="%~dp0pgdata"
set LOG="%~dp0pgdata\start.log"
echo Starting PostgreSQL (restored Odoo cluster) on port 5433...
%PG% start -D %DATA% -o "-p 5433 -h 127.0.0.1" -l %LOG% -w -t 120
if errorlevel 1 (
  echo Failed to start. See %LOG%
  exit /b 1
)
echo PostgreSQL is ready on 127.0.0.1:5433 (user odoo / password 1234)
