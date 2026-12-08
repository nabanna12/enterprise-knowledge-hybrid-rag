# Enterprise Knowledge AI

**AI-Powered Enterprise Knowledge Search and Retrieval System Using Hybrid Retrieval-Augmented Generation (RAG)**

Enterprise Knowledge AI is a local-first Windows desktop application that indexes authorized local folders, extracts structured text and metadata across document formats, generates local embeddings into PostgreSQL (`pgvector`), performs Hybrid Retrieval (Full-Text Search + Dense Vector Search + Reciprocal Rank Fusion + Cross-Encoder Reranking), and answers questions with grounded citations using Local AI (Ollama), Cloud AI (OpenAI API with explicit user consent), or Hybrid routing.

## Current Project Phase

- **Phase 1 (Completed / Awaiting Review):** Environment inspection, fresh project initialization, architecture design, and repository scaffolding.
- See [PROJECT_STATUS.md](PROJECT_STATUS.md) and [LOCAL_ENVIRONMENT_REPORT.md](LOCAL_ENVIRONMENT_REPORT.md) for current details.

## Repository Structure

```text
enterprise-knowledge-ai/
├── backend/          # FastAPI backend, SQLAlchemy models, RAG & extraction services, Celery workers
├── desktop/          # Tauri 2 + React + TypeScript + Tailwind CSS Windows desktop app
├── infrastructure/   # Docker Compose (PostgreSQL + pgvector, Redis) & helper scripts
├── docs/             # Detailed architecture, DB, API, installation, testing, and progress docs
├── ARCHITECTURE.md
├── LOCAL_ENVIRONMENT_REPORT.md
├── PROJECT_STATUS.md
├── DEVELOPMENT_LOG.md
└── TEST_REPORT.md
```

## Quick Start (Overview)

Detailed instructions will be updated as each phase is built in [docs/installation-guide.md](docs/installation-guide.md).

1. Review `LOCAL_ENVIRONMENT_REPORT.md` to verify Python 3.12, Docker Desktop, Node.js, Rust, and optional Tesseract OCR prerequisites.
2. Copy `backend/.env.example` to `backend/.env` when configuring Phase 2+.
3. Follow phase-by-phase verification instructions in `DEVELOPMENT_LOG.md` and `TEST_REPORT.md`.
