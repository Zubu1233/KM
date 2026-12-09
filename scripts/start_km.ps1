$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $ProjectRoot

$ServiceName = 'postgresql-x64-18'
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$LogDirectory = Join-Path $ProjectRoot 'logs'
$LockPath = Join-Path $LogDirectory 'km-streamlit.lock'
$HealthUri = 'http://127.0.0.1:8501/_stcore/health'

if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot '.env'))) {
    throw 'Local .env is missing; no configuration values were displayed.'
}
if (-not (Test-Path -LiteralPath $Python)) {
    throw 'Project virtual environment Python was not found.'
}
$databaseService = Get-Service -Name $ServiceName -ErrorAction Stop
if ($databaseService.Status -ne 'Running') {
    throw "PostgreSQL service $ServiceName is not running. Start it using the approved Windows service procedure."
}

try {
    $health = Invoke-WebRequest -UseBasicParsing -Uri $HealthUri -TimeoutSec 3
    if ($health.StatusCode -eq 200) {
        Write-Output 'KM is already responding on loopback; no second instance was started.'
        exit 0
    }
} catch {
    # No listener is expected before startup; the TCP check below distinguishes a port conflict.
}
if (Test-NetConnection -ComputerName 127.0.0.1 -Port 8501 -InformationLevel Quiet) {
    throw 'Port 8501 is occupied but KM health did not respond; refusing to start another process.'
}

New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$lock = $null
try {
    try {
        $lock = [System.IO.File]::Open(
            $LockPath,
            [System.IO.FileMode]::OpenOrCreate,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::None
        )
    } catch [System.IO.IOException] {
        throw 'Another KM startup script holds the single-instance lock.'
    }

    & $Python (Join-Path $ProjectRoot 'scripts\check_km.py') --database-only
    if ($LASTEXITCODE -ne 0) { throw 'Database preflight failed; Streamlit was not started.' }

    Write-Output 'KM starting on http://127.0.0.1:8501. Press Ctrl+C here for controlled shutdown.'
    & $Python -m streamlit run (Join-Path $ProjectRoot 'app.py') `
        --server.address 127.0.0.1 `
        --server.port 8501 `
        --server.headless true `
        --browser.gatherUsageStats false
    if ($LASTEXITCODE -ne 0) { throw "Streamlit exited with code $LASTEXITCODE." }
} finally {
    if ($null -ne $lock) { $lock.Dispose() }
}
