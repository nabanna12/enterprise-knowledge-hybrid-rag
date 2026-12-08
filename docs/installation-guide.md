# Installation & Packaging Guide

**Status:** Completed (Phase 11 Verified)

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
