# Installation & Packaging Guide

**Status:** Completed (Phase 11 + Dual-Mode Inference Upgrade Verified)

## 1. Host Prerequisites (Windows 11 64-bit)

- **Python 3.12** (`C:\Users\Admin\AppData\Local\Python\pythoncore-3.12-64\python.exe`)
- **Docker Desktop + Docker Compose** (runs isolated `pgvector/pgvector:pg16` on `127.0.0.1:15432` and `redis:7-alpine` on `127.0.0.1:6380`)
- **Ollama (`0.40+`)** on `http://127.0.0.1:11434` with `llama3.2:latest` pulled (`ollama pull llama3.2:latest`)
- **Tesseract OCR `5.4.0`** (`winget install --id UB-Mannheim.TesseractOCR -e` -> `C:\Program Files\Tesseract-OCR\tesseract.exe`)
- **Build-from-source tools (developers only):** Node.js + npm, Rust + Cargo, Visual Studio 2022 MSVC Build Tools, Windows 10/11 SDK, and Microsoft Edge WebView2 Runtime

---

## 2. Automated One-Click Startup (Recommended)

From the project root:

```powershell
.\infrastructure\scripts\start-enterprise-knowledge-ai.ps1
```

Or double-click `infrastructure\scripts\EnterpriseKnowledgeAI.cmd`.

What the launcher performs automatically:
1. Creates `backend\.venv` with Python 3.12 and installs `backend[dev]` if absent.
2. Copies `backend\.env.example` to `backend\.env` with freshly randomized `LOCAL_API_AUTH_TOKEN`, `SECRET_KEY`, and `POSTGRES_PASSWORD` if `backend\.env` does not exist yet (never overwrites existing `.env`).
3. Starts `entka-postgres` (`15432`) and `entka-redis` (`6380`) via `infrastructure\docker\docker-compose.yml`.
4. Runs `python -m alembic upgrade head` inside `backend\`.
5. Starts the Windows Celery worker (`--pool=solo`) and FastAPI (`127.0.0.1:8000`), waits for `/api/v1/health`, and launches the Tauri desktop app.

To stop the background backend & worker processes:

```powershell
.\infrastructure\scripts\stop-enterprise-knowledge-ai.ps1
```

---

## 3. Manual Developer Setup & Testing

### Backend
```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Run backend tests:
```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
```

### Desktop Frontend & Tauri 2 Installer Build
```powershell
cd desktop
npm install
npm run typecheck
npm run test
npm run build
npm run tauri build -- --bundles nsis
```

Build outputs:
- Portable Release Executable: `desktop\src-tauri\target\release\enterprise-knowledge-ai-desktop.exe`
- Windows NSIS Installer: `desktop\src-tauri\target\release\bundle\nsis\Enterprise Knowledge AI_0.1.0_x64-setup.exe`

---

## 4. Configuring Dual-Mode Inference Providers (Local Ollama & Remote FastAPI Server)

### A. Local Ollama Inference (Default Private Mode)
Configure inside `backend/.env`:
- `AI_MODE=local` (or `local_only` for strict offline lock, or `auto` to allow optional fallback)
- `OLLAMA_BASE_URL=http://127.0.0.1:11434`
- `OLLAMA_MODEL=llama3.2:latest` (compact option for 8 GB hosts: `llama3.2:1b`)
- `OLLAMA_KEEP_ALIVE=5m` (keeps model resident between turns to eliminate cold reload overhead)
- `OLLAMA_NUM_CTX=4096` (or `2048` on constrained RAM hosts)
- `OLLAMA_NUM_THREAD=0` (`0` uses Ollama default / host capability recommendation)

### B. Remote FastAPI Inference Server (Explicit Consent & HTTPS Required)
Never place server credentials inside `desktop/` source code. Configure strictly in `backend/.env`:
- `REMOTE_LLM_BASE_URL=https://inference.example.com` (HTTPS enforced unless `REMOTE_LLM_ALLOW_INSECURE_HTTP=true` for trusted testing)
- `REMOTE_LLM_ENDPOINT_PATH=/api/v1/inference/generate`
- `REMOTE_LLM_HEALTH_PATH=/api/v1/health`
- `REMOTE_LLM_API_KEY=<your-bearer-token>`
- `REMOTE_LLM_MODEL=remote-default`
- `REMOTE_LLM_CONSENT_GRANTED=false` (set `true` or toggle explicit consent in Desktop Settings -> **Allow Remote Server Processing**)
- `REMOTE_LLM_PAYLOAD_ENCRYPTION_KEY=` (optional base64 16/24/32-byte key for AES-256-GCM envelope encryption over HTTPS)

### C. Reliability & Request Safeguards
- `LLM_MAX_RETRIES=1`, `LLM_RETRY_BACKOFF_SECONDS=0.5`
- `LLM_CIRCUIT_BREAKER_THRESHOLD=3`, `LLM_CIRCUIT_BREAKER_RESET_SECONDS=60`
- `INFERENCE_RATE_LIMIT_PER_MINUTE=60`, `INFERENCE_MAX_QUERY_CHARS=4000`, `INFERENCE_MAX_PAYLOAD_BYTES=262144`
