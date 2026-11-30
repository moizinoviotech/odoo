# ============================================================
#  setup.ps1 - Ek hi script: database restore + servers start
#  Requirement: PostgreSQL 16 installed (binaries PATH me ya
#  C:\Program Files\PostgreSQL\16\bin)
# ============================================================
param(
    [string]$PgBin = "",
    [string]$DataDir = "C:\pgmain"
)
$ErrorActionPreference = "Stop"

# 1. PostgreSQL binary dhoondho
if (-not $PgBin) {
    $candidates = @(
        "C:\Program Files\PostgreSQL\16\bin",
        "C:\pg16fresh\pgsql\bin"
    )
    foreach ($c in $candidates) {
        if (Test-Path "$c\postgres.exe") { $PgBin = $c; break }
    }
}
if (-not $PgBin) {
    Write-Host "ERROR: PostgreSQL 16 nahi mila. Pehle install karo:" -ForegroundColor Red
    Write-Host "https://www.postgresql.org/download/windows/"
    exit 1
}
Write-Host "PostgreSQL: $PgBin" -ForegroundColor Green

$env:PGPASSWORD = "1234"
$Root = Split-Path -Parent $PSScriptRoot   # repo root

# 2. Database restore (agar C:\pgmain nahi hai)
if (-not (Test-Path "$DataDir\PG_VERSION")) {
    Write-Host "Database restore ho rahi hai (pehli baar)..." -ForegroundColor Yellow
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    # 55MB parts ko join karke extract (GitHub 100MB limit ki wajah se split)
    $parts = Get-ChildItem "$Root\db-dumps\pgmain-backup\base.part.*" | Sort-Object Name
    $joined = "$env:TEMP\pgmain-base.tar.gz"
    if (Test-Path $joined) { Remove-Item $joined }
    $fs = [System.IO.File]::Open($joined, 'Create')
    foreach ($part in $parts) {
        $bytes = [System.IO.File]::ReadAllBytes($part.FullName)
        $fs.Write($bytes, 0, $bytes.Length)
    }
    $fs.Close()
    & tar -xzf $joined -C $DataDir
    Remove-Item $joined
    Write-Host "Database ready: $DataDir" -ForegroundColor Green
} else {
    Write-Host "Database pehle se hai: $DataDir" -ForegroundColor Green
}

# 3. PostgreSQL start (agar band hai)
$pgRunning = Get-NetTCPConnection -LocalPort 5432 -State Listen -ErrorAction SilentlyContinue
if (-not $pgRunning) {
    Write-Host "PostgreSQL start ho raha hai..."
    Start-Process -FilePath "$PgBin\postgres.exe" -ArgumentList "-D `"$DataDir`" -p 5432" -WindowStyle Minimized
    Start-Sleep 8
}

# 4. Servers start
Write-Host "Odoo servers start ho rahe hain..." -ForegroundColor Yellow
Start-Process -FilePath "$Root\.venv\Scripts\python.exe" -ArgumentList "`"$Root\vendor\odoo\odoo-bin`" -c `"$Root\odoo.conf`"" -WindowStyle Minimized
Start-Sleep 3
Start-Process -FilePath "$Root\.venv\Scripts\python.exe" -ArgumentList "`"$Root\vendor\odoo\odoo-bin`" -c `"$Root\odoo-demo.conf`"" -WindowStyle Minimized

Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "  READY! Kholne ke liye:" -ForegroundColor Green
Write-Host "    http://127.0.0.1:8069    (odoo.com mirror)"
Write-Host "    http://127.0.0.1:8070    (trials)"
Write-Host "    Login: moiz@inoviotech.com / moiz1234."
Write-Host "============================================" -ForegroundColor Green
