@echo off
setlocal
cd /d "%~dp0"

echo.
echo Installing the Odoo backend in this folder.
echo Leave this window open.
echo.

where git >nul 2>&1
if errorlevel 1 (
    echo Git is not installed.
    echo Install it from https://git-scm.com/download/win
    echo Then double-click start-backend.cmd again.
    pause
    exit /b 1
)

where python >nul 2>&1
if errorlevel 1 (
    echo Python is not installed.
    echo Install Python 3.12 from https://www.python.org/downloads/windows/
    echo On the first screen, check Add python.exe to PATH.
    echo Then double-click start-backend.cmd again.
    pause
    exit /b 1
)

if not exist "vendor\odoo\odoo-bin" (
    echo Downloading Odoo. This takes a few minutes.
    git clone --depth 1 --branch 20.0 https://github.com/odoo/odoo.git vendor\odoo
    if errorlevel 1 (
        echo The Odoo download failed. Check the internet connection and run this file again.
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating the Python environment.
    python -m venv .venv
    if errorlevel 1 (
        echo Python could not create .venv.
        pause
        exit /b 1
    )
)

echo Installing Python packages. This takes a few minutes.
.venv\Scripts\python -m pip install --upgrade pip wheel
if errorlevel 1 goto pipfail
.venv\Scripts\pip install -r vendor\odoo\requirements.txt
if errorlevel 1 goto pipfail

if not exist odoo.conf copy /Y local-db\odoo.conf.example odoo.conf
if not exist data mkdir data
if not exist data\filestore (
    if exist "%USERPROFILE%\odoo-for-your-pc\data\filestore" (
        xcopy /E /I /Y "%USERPROFILE%\odoo-for-your-pc\data\filestore" data\filestore >nul
    )
)

echo.
echo Starting Odoo.
echo Website:  http://127.0.0.1:8069
echo Backend:  http://127.0.0.1:8069/odoo
echo Login:    admin
echo Password: admin
echo.
.venv\Scripts\python vendor\odoo\odoo-bin -c odoo.conf
echo.
echo Odoo stopped.
pause
exit /b 0

:pipfail
echo.
echo Installing the Python packages failed.
pause
exit /b 1
