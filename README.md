# Enterprise Knowledge AI

**AI-Powered Enterprise Knowledge Search and Retrieval System Using Hybrid Retrieval-Augmented Generation (RAG)**

Enterprise Knowledge AI is a local-first Windows desktop application that indexes authorized local folders, extracts structured text and metadata across document formats (`PDF` + scanned OCR, `DOCX`, `TXT/MD`, `CSV`, `XLSX`, `PPTX`, images), generates local CPU embeddings into PostgreSQL (`pgvector`), performs Hybrid Retrieval (PostgreSQL Full-Text Search + Dense Vector Search + Reciprocal Rank Fusion + Cross-Encoder Reranking), monitors folders in real time with `watchdog`, and answers questions with grounded citations using **Local AI (Ollama)**, **Groq Cloud API** (free-tier compatible OpenAI-compatible HTTPS API with keys stored exclusively inside **Windows Credential Manager**), **Remote FastAPI Server**, or **Automatic** capability- and consent-aware routing with Server-Sent Events (SSE) streaming.

## Project Status

- **Groq Cloud API, Windows Credential Manager & Hybrid Routing Upgrade Completed & Verified** — See [PROJECT_STATUS.md](PROJECT_STATUS.md), [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md), and [TEST_REPORT.md](TEST_REPORT.md).

## Repository Structure

```text
enterprise-knowledge-ai/
├── backend/          # FastAPI backend, SQLAlchemy models, RAG & extraction services, Celery workers
├── desktop/          # Tauri 2 + React 19 + TypeScript + Tailwind CSS Windows desktop app
├── infrastructure/   # Docker Compose (PostgreSQL + pgvector, Redis) & Windows launcher scripts
├── docs/             # Architecture, database design, API docs, installation guide, testing, progress
├── ARCHITECTURE.md
├── LOCAL_ENVIRONMENT_REPORT.md
├── PROJECT_STATUS.md
├── DEVELOPMENT_LOG.md
└── TEST_REPORT.md
```

## Quick Start (Windows)

1. **One-Click Launch (Recommended):**
   - Double-click [infrastructure/scripts/EnterpriseKnowledgeAI.cmd](infrastructure/scripts/EnterpriseKnowledgeAI.cmd) (or run `.\infrastructure\scripts\start-enterprise-knowledge-ai.ps1`), which automatically:
     - Generates `backend/.env` with randomized local credentials if absent
     - Starts isolated Docker Compose (`entka-postgres` on `127.0.0.1:15432`, `entka-redis` on `127.0.0.1:6380`)
     - Applies `alembic upgrade head`
     - Starts Celery (`--pool=solo`) and FastAPI Uvicorn (`http://127.0.0.1:8000`)
     - Launches `desktop/src-tauri/target/release/enterprise-knowledge-ai-desktop.exe`
   - Stop background services cleanly with `.\infrastructure\scripts\stop-enterprise-knowledge-ai.ps1`.
2. **Packaged Windows Installer:**
   - Installer location (after `npm run tauri build -- --bundles nsis`): `desktop/src-tauri/target/release/bundle/nsis/Enterprise Knowledge AI_0.1.0_x64-setup.exe`.
3. See [docs/installation-guide.md](docs/installation-guide.md) and [docs/api-documentation.md](docs/api-documentation.md) for full details.
