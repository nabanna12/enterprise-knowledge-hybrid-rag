$ErrorActionPreference = "SilentlyContinue"

$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$PidFile = Join-Path $RepoRoot "logs\service-pids.json"

if (-not (Test-Path $PidFile)) {
    Write-Host "[Enterprise Knowledge AI] No tracked service PID file found at $PidFile."
    exit 0
}

$pids = Get-Content $PidFile -Raw | ConvertFrom-Json
foreach ($key in @("uvicorn_pid", "celery_pid")) {
    $procId = $pids.$key
    if ($procId) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc) {
            Stop-Process -Id $procId -Force
            Write-Host "[Stopped] $key ($procId)"
        }
    }
}

Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
Write-Host "[Enterprise Knowledge AI] Local backend & worker processes stopped."
