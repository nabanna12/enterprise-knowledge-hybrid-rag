param(
    [switch]$NoDesktop,
    [switch]$Dev,
    [switch]$ForceRestart
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$BackendDir = Join-Path $RepoRoot "backend"
$DesktopDir = Join-Path $RepoRoot "desktop"
$ComposeFile = Join-Path $RepoRoot "infrastructure\docker\docker-compose.yml"
$LogsDir = Join-Path $RepoRoot "logs"
$PidFile = Join-Path $LogsDir "service-pids.json"
$EnvFile = Join-Path $BackendDir ".env"
$EnvExample = Join-Path $BackendDir ".env.example"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

function New-RandomSecret {
    param([int]$Bytes = 24)
    $buf = New-Object byte[] $Bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buf)
    return ([Convert]::ToBase64String($buf) -replace '[+/=]', '')
}

function Test-LocalPort {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $iar.AsyncWaitHandle.WaitOne(400, $false)
        if ($connected -and $client.Connected) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

Write-Host "[Enterprise Knowledge AI] Repo root: $RepoRoot"

# 1. Ensure Python 3.12 virtual environment exists
if (-not (Test-Path $VenvPython)) {
    Write-Host "[Setup] Creating Python 3.12 virtual environment at backend\.venv..."
    $py312 = "C:\Users\$env:USERNAME\AppData\Local\Python\pythoncore-3.12-64\python.exe"
    if (-not (Test-Path $py312)) {
        $py312 = "python"
    }
    & $py312 -m venv (Join-Path $BackendDir ".venv")
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -e "$BackendDir[dev]"
}

# 2. Ensure backend/.env exists with randomized local secrets (never overwrite existing .env)
if (-not (Test-Path $EnvFile)) {
    Write-Host "[Setup] Generating backend\.env from .env.example with local random secrets..."
    $content = Get-Content $EnvExample -Raw
    $pgPass = New-RandomSecret 18
    $apiTok = New-RandomSecret 24
    $secKey = New-RandomSecret 24
    $content = $content -replace 'LOCAL_API_AUTH_TOKEN=change-me-local-dev-token', "LOCAL_API_AUTH_TOKEN=$apiTok"
    $content = $content -replace 'SECRET_KEY=change-me-secret-key', "SECRET_KEY=$secKey"
    $content = $content -replace 'POSTGRES_PASSWORD=change-me-postgres-password', "POSTGRES_PASSWORD=$pgPass"
    $content = $content -replace 'postgresql\+psycopg://eka_user:change-me-postgres-password@', "postgresql+psycopg://eka_user:$pgPass@"
    Set-Content -Path $EnvFile -Value $content -Encoding UTF8
}

# 3. Start isolated PostgreSQL + Redis containers if not already listening
if ((-not (Test-LocalPort 15432)) -or (-not (Test-LocalPort 6380))) {
    Write-Host "[Infra] Starting isolated PostgreSQL (15432) and Redis (6380) via Docker Compose..."
    docker compose -f $ComposeFile up -d
    for ($i = 0; $i -lt 30; $i++) {
        if ((Test-LocalPort 15432) -and (Test-LocalPort 6380)) { break }
        Start-Sleep -Seconds 1
    }
}

# 4. Run idempotent Alembic schema migrations
Write-Host "[DB] Running Alembic migrations (upgrade head)..."
Push-Location $BackendDir
try {
    & $VenvPython -m alembic upgrade head
} finally {
    Pop-Location
}

$pids = @{}
if (Test-Path $PidFile) {
    try {
        $existing = Get-Content $PidFile -Raw | ConvertFrom-Json
        if ($existing.celery_pid) { $pids["celery_pid"] = $existing.celery_pid }
        if ($existing.uvicorn_pid) { $pids["uvicorn_pid"] = $existing.uvicorn_pid }
    } catch {}
}

function Test-BackendHasRequiredRoutes {
    try {
        $openapi = Invoke-RestMethod -Uri "http://127.0.0.1:8000/openapi.json" -TimeoutSec 3
        $paths = $openapi.paths.PSObject.Properties.Name
        return ($paths -contains "/api/v1/evaluation/datasets") -and ($paths -contains "/api/v1/search/compare")
    } catch {
        return $false
    }
}

# 5. Restart outdated/stale backend if requested or missing required routes
$StopScript = Join-Path $PSScriptRoot "stop-enterprise-knowledge-ai.ps1"
if (Test-LocalPort 8000) {
    $hasLatestRoutes = Test-BackendHasRequiredRoutes
    if ($ForceRestart -or (-not $hasLatestRoutes)) {
        if ($ForceRestart) {
            Write-Host "[API] -ForceRestart specified; stopping existing backend/worker..."
        } else {
            Write-Host "[API] Existing backend on port 8000 is stale (missing evaluation/comparison routes); restarting cleanly..."
        }
        & $StopScript
        for ($i = 0; $i -lt 20; $i++) {
            if (-not (Test-LocalPort 8000)) { break }
            Start-Sleep -Milliseconds 300
        }
        $pids = @{}
    }
}

# 6. Start Celery (--pool=solo) and FastAPI Uvicorn if backend port 8000 is not already up
if (-not (Test-LocalPort 8000)) {
    Write-Host "[Worker] Starting Windows Celery worker (--pool=solo)..."
    $celeryOut = Join-Path $LogsDir "celery.log"
    $celeryErr = Join-Path $LogsDir "celery.err.log"
    $celeryProc = Start-Process -FilePath $VenvPython `
        -ArgumentList "-m", "celery", "-A", "app.workers.celery_app:celery_app", "worker", "--pool=solo", "--loglevel=info" `
        -WorkingDirectory $BackendDir `
        -RedirectStandardOutput $celeryOut `
        -RedirectStandardError $celeryErr `
        -WindowStyle Hidden `
        -PassThru
    $pids["celery_pid"] = $celeryProc.Id

    Write-Host "[API] Starting FastAPI Uvicorn on http://127.0.0.1:8000..."
    $apiOut = Join-Path $LogsDir "uvicorn.log"
    $apiErr = Join-Path $LogsDir "uvicorn.err.log"
    $apiProc = Start-Process -FilePath $VenvPython `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $BackendDir `
        -RedirectStandardOutput $apiOut `
        -RedirectStandardError $apiErr `
        -WindowStyle Hidden `
        -PassThru
    $pids["uvicorn_pid"] = $apiProc.Id

    $pids | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

    for ($i = 0; $i -lt 40; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/v1/health" -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200) {
                Write-Host "[API] Backend ready on http://127.0.0.1:8000"
                break
            }
        } catch {}
        Start-Sleep -Milliseconds 500
    }
} else {
    Write-Host "[API] Backend already listening on http://127.0.0.1:8000"
}

if ($NoDesktop) {
    Write-Host "[Done] Backend services ready (-NoDesktop specified)."
    exit 0
}

$ReleaseExe = Join-Path $DesktopDir "src-tauri\target\release\enterprise-knowledge-ai-desktop.exe"
if ($Dev -or -not (Test-Path $ReleaseExe)) {
    Write-Host "[Desktop] Launching Tauri dev shell..."
    Push-Location $DesktopDir
    try {
        npm run tauri dev
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[Desktop] Launching $ReleaseExe..."
    Start-Process -FilePath $ReleaseExe -WorkingDirectory $DesktopDir
}
