# Final Build & Product Acceptance Report

**Project:** Enterprise Knowledge AI  
**Date:** 2026-12-08  
**Build Version:** `0.1.0`  
**Overall Acceptance Status:** **Build & Automated Verification Passed — Pending Manual Installed-App Acceptance Verification**

---

## 1. Release Artifacts (Task 1 — Verified Present)

| Artifact | Exact Absolute Windows Path | Size (Bytes) | SHA-256 |
| :--- | :--- | ---: | :--- |
| **Desktop Release Executable** | `C:\Users\Admin\.gemini\antigravity\scratch\enterprise-knowledge-ai\desktop\src-tauri\target\release\enterprise-knowledge-ai-desktop.exe` | `9,751,552` | `EC71AE5FADCD7C7581A555953D4339B9F99083BA98B6AA8F951129D0A3E941AF` |
| **Windows NSIS Setup Installer** | `C:\Users\Admin\.gemini\antigravity\scratch\enterprise-knowledge-ai\desktop\src-tauri\target\release\bundle\nsis\Enterprise Knowledge AI_0.1.0_x64-setup.exe` | `2,143,687` | `655D80240892731D29A5F385F28950CC7C9A51E33D6D8385D0FF6560EADD1CD7` |

---

## 2. Installer Configuration & Dependency Audit (Task 2 — Verified)

### Included Inside the Desktop Executable & NSIS Installer
- **Embedded Frontend Bundle (`desktop/dist/`):** `index.html` (`469` bytes), `assets/index-BWl8LZ8N.js` (`310,228` bytes), `assets/index-CN7lrlJi.css` (`18,980` bytes), `assets/core-DV6XEvTN.js` (`96` bytes), `assets/dist-js-CNF69EbB.js` (`172` bytes) — compiled into the Rust binary via `tauri::generate_context!()`.
- **Icons & Windows Resources:** `32x32.png`, `128x128.png`, `icon.ico`, `icon.png` embedded via `tauri-winres`.
- **Security & Capabilities:** `tauri.conf.json` localhost-only CSP (`127.0.0.1:8000` / `localhost:8000`) and `capabilities/default.json` (`core:default`, `dialog:default`, `dialog:allow-open`).
- **NSIS Packaging Behavior (`desktop/src-tauri/target/release/nsis/x64/installer.nsi`):**
  - Install mode: `currentUser` (`RequestExecutionLevel user`, no admin UAC required).
  - Default install path: `%LOCALAPPDATA%\Enterprise Knowledge AI` (`C:\Users\<User>\AppData\Local\Enterprise Knowledge AI\`).
  - Installs `enterprise-knowledge-ai-desktop.exe` and `uninstall.exe`, registers `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Enterprise Knowledge AI`, creates Start Menu shortcut (`$SMPROGRAMS\Enterprise Knowledge AI.lnk`), offers Desktop shortcut, and bootstraps WebView2 (`downloadBootstrapper`) if missing.

### External Runtime Dependencies (NOT Self-Contained in the NSIS Installer)
The NSIS `installer.nsi` `; Copy resources` and `; Copy external binaries` sections are empty. The installed desktop `.exe` requires the following local host runtime components to be present and running:
1. **Python 3.12 Backend (`backend/.venv`):** FastAPI + Uvicorn (`127.0.0.1:8000`), Celery (`--pool=solo`), `pymupdf`, `python-docx`, `openpyxl`, `python-pptx`, `pytesseract`, `tiktoken`, CPU `torch` + `sentence-transformers` (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`), `watchdog`, `alembic`.
2. **PostgreSQL 16 + `pgvector`:** Running on `127.0.0.1:15432` (Docker Compose `entka-postgres`).
3. **Redis 7:** Running on `127.0.0.1:6380` (Docker Compose `entka-redis`).
4. **Ollama (`0.40.21`):** Running on `http://127.0.0.1:11434` with `llama3.2:latest`.
5. **Tesseract OCR (`5.4.0`):** `C:\Program Files\Tesseract-OCR\tesseract.exe` (for scanned PDF/image OCR).
6. **Microsoft Edge WebView2 Runtime:** Verified installed on host.

> **Important Note for Installed Execution:** Because the installed binary resides in `%LOCALAPPDATA%\Enterprise Knowledge AI\` rather than the project workspace, start the backend + Celery worker first via `.\infrastructure\scripts\start-enterprise-knowledge-ai.ps1 -NoDesktop` (or `EnterpriseKnowledgeAI.cmd -NoDesktop`), and enter `LOCAL_API_AUTH_TOKEN` from `backend\.env` into the Welcome/Settings screen on first launch.

---

## 3. Automated Verification Results (Pre-Install)

| Test Suite | Procedure | Result | Evidence | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Backend Automated Suite** | `.\.venv\Scripts\pytest.exe -v` | 59/59 passed (`190.80s`) | Unit (40), Security (4), Perf (1), Mocked OpenAI (2), Live Integration/E2E (12) | **PASSED (Automated)** |
| **Desktop Typecheck, Vitest & Vite Build** | `npm run typecheck; npm run test; npm run build` | `tsc` 0 errors; Vitest 3/3 (+1 live E2E passed separately); `vite build` 0 | `desktop/dist/` generated (`10.48s`) | **PASSED (Automated)** |
| **Live UI-to-Backend E2E** | `npx vitest run src/test/live_e2e.test.tsx` vs Uvicorn `18011` | 1/1 passed (`12.17s`) | Unmocked React `<App />` -> live FastAPI -> PostgreSQL -> Ollama | **PASSED (Automated)** |
| **Tauri Windows Release & NSIS Build** | `npm run tauri build -- --bundles nsis` | Exit 0 (`8m 43s`) | Generated `.exe` (`9.30 MiB`) & NSIS setup (`2.04 MiB`) | **PASSED (Automated)** |
| **Launcher Startup & Stop Roundtrip** | `start-enterprise-knowledge-ai.ps1 -NoDesktop` -> `/api/v1/health` -> `stop` | Exit 0, `status: ok` | `api`, `postgres`, `pgvector`, `redis` all `up` | **PASSED (Automated)** |

---

## 4. Manual Installed Windows Application Acceptance Tests (Tasks 3 & 4 — Pending User Execution)

| Test Name | Procedure | Expected Result | Status |
| :--- | :--- | :--- | :--- |
| **NSIS Installer Launch & Install** | Run `Enterprise Knowledge AI_0.1.0_x64-setup.exe` | Installs to `%LOCALAPPDATA%\Enterprise Knowledge AI` without errors | **PENDING MANUAL** |
| **Start Menu Shortcut & Launch** | Launch from Start Menu (`Enterprise Knowledge AI`) | Installed `.exe` opens desktop window cleanly | **PENDING MANUAL** |
| **UI Startup & Backend Connectivity** | Start backend (`-NoDesktop`), paste `LOCAL_API_AUTH_TOKEN`, click Save & Verify | Dashboard shows `Connected` and `postgres`/`pgvector`/`redis` `UP` | **PENDING MANUAL** |
| **Local Folder Selection** | Sources -> `Browse...` -> select test folder -> Authorize | Native Windows folder picker populates path and creates source | **PENDING MANUAL** |
| **Ingestion & Multi-Format Extraction** | Scan folder containing `.pdf`, `.docx`, `.txt` | All 3 files extract cleanly without modifying originals | **PENDING MANUAL** |
| **Chunks & Embeddings** | Documents -> Preview -> Indexed Chunks tab | Chunks show `BAAI/bge-small-en-v1.5 (384d)` | **PENDING MANUAL** |
| **Keyword, Semantic & Hybrid Search** | Hybrid Search -> run `keyword`, `semantic`, `hybrid` queries | Ranked snippets with scores and preview buttons | **PENDING MANUAL** |
| **RAG Q&A, Citations & Ollama** | RAG Chat -> ask question -> click citation chip | Grounded `llama3.2:latest` answer + Citation Drawer opens | **PENDING MANUAL** |
| **Watchdog Create / Modify / Delete** | Dashboard -> Start Watcher -> add/edit/delete `.txt` in folder | Document list & chunks update automatically | **PENDING MANUAL** |
| **Restart & Data Persistence** | Close & relaunch installed app (and restart backend if needed) | Sources, indexed docs, and chat history persist | **PENDING MANUAL** |
| **Uninstaller Verification** | Run `%LOCALAPPDATA%\Enterprise Knowledge AI\uninstall.exe` | Removes installed binary & Start Menu shortcut cleanly | **PENDING MANUAL** |
