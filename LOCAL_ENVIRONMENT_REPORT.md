# Local Environment Report

**Inspection Date:** 2026-12-08  
**Host OS:** Microsoft Windows 11 Pro (Version `10.0.26100`, Build `26100`, 64-bit)  
**Target Project Path:** `C:\Users\Admin\.gemini\antigravity\scratch\enterprise-knowledge-ai`

---

## 1. Detected System & Toolchain Versions

| Component | Status | Detected Details |
| :--- | :--- | :--- |
| **Operating System** | Detected | Microsoft Windows 11 Pro, Version `10.0.26100` (Build `26100`), 64-bit *(differs from previously reported Home Single Language)* |
| **System RAM** | Detected | `7.89 GB` Total Physical Memory (`3.14 GB` free at inspection time) |
| **Disk Space (`C:\`)** | Detected | `45.27 GB` Free (`60.46 GB` Used) |
| **GPU** | Detected | `Intel(R) HD Graphics 520` (Driver `30.0.101.1338`, `1 GB` shared adapter RAM). **No discrete CUDA GPU detected.** |
| **Python 3.12** | Installed | `Python 3.12.10` (`C:\Users\Admin\AppData\Local\Python\pythoncore-3.12-64\python.exe`), `pip 25.0.1` |
| **Python 3.14** | Installed | `Python 3.14.8` (`C:\Users\Admin\AppData\Local\Python\pythoncore-3.14-64\python.exe`, also linked as default `C:\Users\Admin\AppData\Local\Python\bin\python.exe`) |
| **Python Virtual Environments** | None Found | No pre-existing virtual environments found under `%USERPROFILE%` or `~/.virtualenvs` |
| **Node.js** | Installed | `v26.13.1` (`C:\Program Files\nodejs\node.exe`) |
| **npm** | Installed | `12.2.2` |
| **Rust (`rustc`)** | Installed | `rustc 1.100.0 (0ef1bc386 2026-11-09)` (`C:\Users\Admin\.cargo\bin\rustc.exe`) |
| **Cargo** | Installed | `cargo 1.100.0 (3acc79c0c 2026-11-05)` |
| **Git** | Installed | `git version 2.55.0.windows.5` |
| **Tauri 2 Prerequisites** | Partially Installed | Visual Studio 2022 MSVC Build Tools (`C:\Program Files\Microsoft Visual Studio\2022\...\VC\Tools\MSVC`), Windows 10/11 SDK (`10.0.26100.0`), and Microsoft Edge WebView2 Runtime (`C:\Program Files (x86)\Microsoft\EdgeWebView\Application`) are present. Global `cargo-tauri` CLI is not installed (will install `@tauri-apps/cli` locally inside `desktop/` in Phase 9). |
| **Docker Desktop** | Installed (Stopped) | Docker Client `29.8.2` (`C:\Users\Admin\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe`, context `desktop-linux`). Daemon not currently running (`//./pipe/dockerDesktopLinuxEngine` unavailable). |
| **Docker Compose** | Installed | `Docker Compose version v5.5.1` |
| **WSL2** | Installed (Docker Distro Only) | `wsl.exe` installed, default version `2`. Only `docker-desktop` distro is present (currently `Stopped`). No separate Ubuntu/Linux WSL2 development distro is installed. |
| **Ollama** | Installed & Active | `ollama version is 0.40.21` (`C:\Users\Admin\AppData\Local\Programs\Ollama\ollama.exe`). Models already pulled: `llama3.2:latest` (`2.0 GB`), `nomic-embed-text:latest` (`274 MB`). |
| **OS Secret Store (`keyring`)** | Verified (`2026-12-10`) | `keyring==25.6.0` using `WinVaultKeyring` (Windows Credential Manager); verified live `set_password` / `get_password` / `delete_password` roundtrip. |
| **Tesseract OCR** | Installed (Phase 3) | `UB-Mannheim.TesseractOCR` Version `5.4.0.20240606` installed via `winget` (`C:\Program Files\Tesseract-OCR\tesseract.exe`), verified live with `pytesseract`. |
| **Winget** | Installed | `C:\Users\Admin\AppData\Local\Microsoft\WindowsApps\winget.exe` |

---

## 2. Missing Dependencies & Runtime Requirements

1. **Tesseract OCR (Required for Phase 3 OCR):**
   - `pytesseract` only provides Python bindings; the native Windows Tesseract binary (`tesseract.exe`) and `eng.traineddata` must be installed.
   - **Recommended Installation (User Approval Required Before Running):**
     - Option A (Winget): `winget install --id UB-Mannheim.TesseractOCR -e`
     - Option B (Manual Installer): Download the official Windows 64-bit installer from UB-Mannheim Tesseract GitHub releases and install to `C:\Program Files\Tesseract-OCR\`.
   - Not blocking Phase 1 or Phase 2; required before Phase 3 OCR tests.

2. **Docker Desktop Running State (Required for Phase 2):**
   - Docker Desktop is installed (`29.8.2`, Compose `v5.5.1`) but currently stopped.
   - Needs to be started before Phase 2 database & Redis container verification.

3. **Project Python Virtual Environment (`backend/.venv`) (Required for Phase 2):**
   - Will be created locally inside `backend\.venv` using Python `3.12.10` (`C:\Users\Admin\AppData\Local\Python\pythoncore-3.12-64\python.exe -m venv backend\.venv`) so it does not affect system Python or Python 3.14.

4. **Local Tauri CLI (`@tauri-apps/cli`) (Required for Phase 9):**
   - Will be installed locally as a devDependency in `desktop/package.json` rather than globally modifying Cargo/system state.

---

## 3. Compatibility & Hardware Constraints Analysis

1. **8 GB RAM + CPU-Only Execution (`7.89 GB` RAM, `Intel HD Graphics 520`):**
   - Running Docker Desktop (WSL2 VM) + PostgreSQL + Redis + FastAPI + ML models + Ollama (`llama3.2:latest`, ~2 GB) + Vite/Tauri simultaneously will pressure an 8 GB RAM host.
   - **Mitigation Decisions:**
     - Use compact, CPU-efficient local models: `BAAI/bge-small-en-v1.5` (384-dim, ~130 MB) or `nomic-embed-text` via Ollama/SentenceTransformers (pinned consistently per vector column; default 384-dim `BAAI/bge-small-en-v1.5` in `sentence-transformers`), and `cross-encoder/ms-marco-MiniLM-L-6-v2` (~90 MB) for reranking.
     - Configure Redis with `--maxmemory 256mb` in `docker-compose.yml`.
     - Recommend capping WSL2 memory in `%USERPROFILE%\.wslconfig` (e.g., `memory=2GB` or `3GB`) if Docker Desktop consumes excessive RAM (user approval required before creating/editing `.wslconfig`).
     - Load embedding/reranker models lazily and avoid keeping multiple large models resident simultaneously.

2. **Python 3.12 vs Python 3.14:**
   - Default `python` in `C:\Users\Admin\AppData\Local\Python\bin\python.exe` resolves to `3.14.8`.
   - **Decision:** Explicitly pin `>=3.12,<3.13` in `backend/pyproject.toml` and invoke `C:\Users\Admin\AppData\Local\Python\pythoncore-3.12-64\python.exe` to build `backend\.venv`, ensuring full wheel compatibility with `torch`, `sentence-transformers`, `pymupdf`, `celery`, and `psycopg`.

3. **Node.js `v26.13.1`:**
   - Node 26 is newer than current LTS releases. Pure JS/TS tooling (React, Vite, Tailwind, Tauri CLI) typically works, though Playwright or native bindings will be verified explicitly in Phase 9/10 without downgrading the user's Node installation.

4. **Windows Celery Execution Architecture:**
   - Celery's default `prefork` pool is unsupported on Windows.
   - Because no separate Ubuntu WSL2 distro is installed (only `docker-desktop`), and local Windows folders must be accessed securely without exposing the entire `C:\` drive to Docker:
     - **Development Architecture:** Run PostgreSQL + Redis in Docker; run FastAPI and Celery worker locally on Windows inside Python 3.12 `.venv` using `--pool=solo` (or `--pool=threads` for I/O-bound orchestration) so path validation strictly enforces authorized Windows folders.
     - **Alternative / Packaged Desktop Architecture:** Evaluated in `ARCHITECTURE.md` (either bundled Python FastAPI + embedded task worker / `solo` pool managed by Tauri sidecar lifecycle, avoiding requiring end users to install Docker Desktop manually on target machines — to be evaluated and verified in Phase 2 and Phase 11).

---

## 4. Recommended Development Configuration

- **Python:** `3.12.10` in isolated `backend\.venv`
- **Databases (Dev):** PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`) and Redis 7 (`redis:7-alpine`) via Docker Compose
- **Local LLM:** Ollama `0.40.21` with `llama3.2:latest` (`http://127.0.0.1:11434`)
- **Embedding Model:** `BAAI/bge-small-en-v1.5` (384 dimensions, CPU)
- **Reranker Model:** `cross-encoder/ms-marco-MiniLM-L-6-v2` (CPU)
- **Desktop:** Tauri 2 + React + TypeScript + Tailwind CSS
