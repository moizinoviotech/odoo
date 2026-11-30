# One-click start for the whole Odoo stack.
$wd = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $wd '.venv\Scripts\python.exe'

function Test-Port($p) {
    return (Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | Measure-Object).Count -gt 0
}

# 1) PostgreSQL
if (-not (Test-Port 5432)) {
    Write-Host "Starting PostgreSQL..."
    & $py (Join-Path $wd 'local-db\pg_start.py')
    Start-Sleep -Seconds 6
}
if (-not (Test-Port 5432)) { Write-Host "ERROR: PostgreSQL did not start"; exit 1 }
Write-Host "PostgreSQL OK (5432)"

# 2) Odoo sites
$sites = @(
    @{ conf = 'odoo.conf';       port = 8069 },
    @{ conf = 'odoo-demo.conf';  port = 8070 },
    @{ conf = 'odoopc.conf';     port = 8081 }
)
foreach ($s in $sites) {
    if (-not (Test-Port $s.port)) {
        $log = Join-Path $wd "local-db\logs\run-$($s.port).log"
        Start-Process -FilePath $py -ArgumentList "vendor\odoo\odoo-bin -c $($s.conf)" `
            -WorkingDirectory $wd -RedirectStandardOutput $log `
            -RedirectStandardError "$log.err" -WindowStyle Hidden | Out-Null
        Write-Host "Started $($s.conf) on $($s.port)"
    }
}
Start-Sleep -Seconds 20
foreach ($s in $sites) {
    $state = if (Test-Port $s.port) { 'UP' } else { 'DOWN' }
    Write-Host "$($s.port) $state"
}
Write-Host ""
Write-Host "Backend : http://127.0.0.1:8069/odoo   (admin/admin)"
Write-Host "Demo    : http://127.0.0.1:8070/odoo"
Write-Host "PC      : http://127.0.0.1:8081/odoo"
