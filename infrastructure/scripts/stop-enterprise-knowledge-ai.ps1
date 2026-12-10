$ErrorActionPreference = "SilentlyContinue"

$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$PidFile = Join-Path $RepoRoot "logs\service-pids.json"

function Stop-ProcessTree {
    param([int]$RootPid)
    if (-not $RootPid) { return }
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$RootPid"
    foreach ($child in $children) {
        Stop-ProcessTree -RootPid ([int]$child.ProcessId)
    }
    $proc = Get-Process -Id $RootPid -ErrorAction SilentlyContinue
    if ($proc) {
        Stop-Process -Id $RootPid -Force
        Write-Host "[Stopped] PID $RootPid ($($proc.ProcessName))"
    }
}

if (Test-Path $PidFile) {
    $pids = Get-Content $PidFile -Raw | ConvertFrom-Json
    foreach ($key in @("uvicorn_pid", "celery_pid")) {
        $procId = $pids.$key
        if ($procId) {
            Stop-ProcessTree -RootPid ([int]$procId)
        }
    }
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "[Enterprise Knowledge AI] No tracked service PID file found at $PidFile."
}

# Clean up any orphaned child uvicorn/celery processes from virtualenv trampolines on Windows
$orphans = Get-CimInstance Win32_Process | Where-Object {
    ($_.CommandLine -match "uvicorn\s+app\.main:app") -or
    ($_.CommandLine -match "celery.*app\.workers\.celery_app:celery_app")
}
foreach ($orphan in $orphans) {
    $opid = [int]$orphan.ProcessId
    if ($opid -gt 0) {
        Stop-Process -Id $opid -Force -ErrorAction SilentlyContinue
        Write-Host "[Stopped Orphan] PID $opid ($($orphan.Name))"
    }
}

Write-Host "[Enterprise Knowledge AI] Local backend & worker processes stopped."
