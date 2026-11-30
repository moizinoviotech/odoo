@echo off
cd /d "%~dp0"

echo.
echo Starting the Odoo DEMO site (database: odoo_demo).
echo Leave this window open.
echo.
echo Demo website:  http://127.0.0.1:8070
echo Demo backend:  http://127.0.0.1:8070/odoo
echo Login:         admin
echo Password:      admin
echo.

.venv\Scripts\python vendor\odoo\odoo-bin -c odoo-demo.conf
echo.
echo Odoo demo stopped.
pause
