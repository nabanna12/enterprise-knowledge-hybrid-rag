# Enterprise Knowledge AI — System Architecture

## 1. High-Level Architectural Overview

Enterprise Knowledge AI is a **local-first Windows desktop knowledge assistant** built with a decoupled desktop frontend (**Tauri 2 + React + TypeScript**) communicating over authenticated `127.0.0.1` HTTP APIs with a **Python 3.12 FastAPI backend**, backed by **PostgreSQL + pgvector** (relational metadata, Full-Text Search, and dense vector similarity), **Redis** (task queue & job state), **Celery** (asynchronous ingestion & re-indexing), **Watchdog** (real-time file monitoring), and pluggable **AI Providers** (**Ollama** local inference by default, **Groq Cloud API** / **RemoteFastAPIProvider** / **OpenAI** only when explicitly consented, with API keys stored exclusively inside **Windows Credential Manager** via `keyring`).

```text
+-------------------------------------------------------------------------+
|                    Windows Desktop Application (Tauri 2)                |
|  +-------------------------------------------------------------------+  |
|  |  React + TypeScript + Tailwind CSS UI                             |  |
|  |  Dashboard | Sources | Browser & Preview | Hybrid Search | Chat   |  |
|  +---------------------------------+---------------------------------+  |
|                                    | Authenticated Localhost HTTP       |
+------------------------------------+------------------------------------+
                                     v
+-------------------------------------------------------------------------+
|               FastAPI Backend (Python 3.12, 127.0.0.1:8000)             |
|  +--------------------+  +---------------------+  +------------------+  |
|  | API Routes & Auth  |  | Hybrid RAG Engine   |  | AI Provider Hub  |  |
|  | - Local Token Auth |  | - Query Processing  |  | - Local (Ollama) |  |
|  | - Path Validation  |  | - FTS + pgvector    |  | - Cloud (OpenAI) |  |
|  | - Audit Logging    |  | - RRF + Reranker    |  | - Hybrid Policy  |  |
|  +---------+----------+  +----------+----------+  +--------+---------+  |
|            |                        |                      |            |
|  +---------v------------------------v----------------------v---------+  |
|  | SQLAlchemy + Alembic Repository Layer                             |  |
|  +---------+-----------------------------------------------+---------+  |
+------------|-----------------------------------------------|------------+
             |                                               |
             v                                               v
+-------------------------------+       +---------------------------------+
| PostgreSQL 16 + pgvector      |       | Redis 7 + Celery Worker         |
| - Users / Orgs / Sources      |       | - Ingestion & OCR Queue         |
| - Documents & Chunks (FTS)    |       | - Incremental Re-indexing       |
| - Embeddings (vector(384))    |       | - Watchdog Event Debouncing     |
| - Conversations & Citations   |       | - Retry & Reconciliation        |
+-------------------------------+       +---------------------------------+
                                                       ^
                                                       |
                                        +--------------+------------------+
                                        | Watchdog File Monitor           |
                                        | Authorized Windows Folders Only |
                                        +---------------------------------+
```

---

## 2. Core Subsystems

### 2.1 Desktop Layer (`desktop/`)
- **Tauri 2 (`src-tauri/`):** Native Windows shell, WebView2 renderer, native OS folder picker dialogs, opening local files at referenced pages/locations, and managing local service lifecycle/health checks.
- **React + TypeScript + Tailwind CSS (`src/`):** Modular pages (`Welcome`, `Dashboard`, `Sources`, `Documents`, `Preview`, `Search`, `Chat`, `History`, `Settings`), theme support (dark/light), loading/error boundaries, and citation drawer.

### 2.2 Backend API & Security (`backend/app/`)
- **FastAPI (`main.py`, `api/routes/`):** REST endpoints bound strictly to `127.0.0.1`, protected by a locally generated API authentication token (`LOCAL_API_AUTH_TOKEN`).
- **Path & Folder Authorization (`core/security.py`):** Every file scan, extraction, preview, or open action resolves canonical paths (`Path.resolve()`) and verifies the target resides inside an explicitly user-authorized `knowledge_sources` root, blocking path traversal (`..`, symlink escapes).
- **Prompt Injection Defense:** Extracted document text is strictly isolated inside delimited untrusted evidence blocks in RAG prompts; the backend never executes commands or code found in documents.

### 2.3 Document Ingestion & Processing Pipeline (`services/`)
1. **`file_scanner/`:** Walks authorized folders, computes SHA-256 file hashes, detects additions/updates/deletions, skips unsupported or oversized files cleanly.
2. **`extraction/`:** Format-specific extractors (`PyMuPDF` for PDF + scanned page detection, `Tesseract OCR` via `pytesseract` for scanned PDFs/images, `python-docx`, `openpyxl`, `python-pptx`, `pandas`/CSV, UTF-8/fallback TXT). Original files are opened read-only and never modified.
3. **`preprocessing/` & `chunking/`:** Text cleaning/normalization, section & page number tracking, token-aware chunking (`500–800` tokens target, `75–120` tokens overlap, configurable via `ModelConfig`/`Settings`, using `tiktoken` `cl100k_base`).
4. **`embeddings/` & `repositories/chunks.py`:** Local CPU embedding generation (`BAAI/bge-small-en-v1.5`, 384-dim) with batching, dimension validation, model version metadata, and transactional storage of `document_chunks` (with PostgreSQL `tsvector`) + `embeddings` (`pgvector`), plus `/api/v1/documents/{id}/chunks` and `/api/v1/documents/{id}/reindex` for inspection and atomic re-indexing.

### 2.4 Hybrid Retrieval & RAG Orchestration (`services/retrieval/`, `reranking/`, `rag/`)
1. **Keyword Search:** PostgreSQL `tsvector` / `ts_rank_cd` full-text search with GIN index over `document_chunks`.
2. **Dense Vector Search:** `pgvector` cosine distance (`<=>`) over `embeddings` with HNSW/IVFFlat index.
3. **Metadata & Folder Filtering:** Scoped by authorized `knowledge_source_id`, file type, or date range.
4. **Reciprocal Rank Fusion (RRF):** Combines keyword and vector rankings (`1 / (k + rank)`).
5. **Cross-Encoder Reranking:** `cross-encoder/ms-marco-MiniLM-L-6-v2` scores top candidate pairs `(query, chunk)` for final precision.
6. **RAG Grounding & Refusal:** Builds cited context with filename + page number; refuses/discloses insufficient evidence when similarity/rerank scores or context coverage are inadequate.

### 2.5 Hybrid AI Provider Layer (`services/ai_providers/`, `services/inference/`, `core/secrets.py`)
- Common abstract interface (`BaseAIProvider`) with health checks, NDJSON/SSE streaming, timeouts, circuit breaking, and token/usage tracking.
- **OS-Native Secret Storage (`core/secrets.py`):** API keys saved from Settings are stored exclusively in **Windows Credential Manager** (`keyring` `WinVaultKeyring`), retrieved only inside the backend process, masked from logs, never stored in PostgreSQL plaintext or frontend storage, and never fall back silently to plaintext.
- **`local` / `local_only`:** Calls local Ollama (`http://127.0.0.1:11434`, `llama3.2:latest`). Zero external network calls.
- **`cloud` / `cloud_only` / `server`:** Calls **Groq Cloud API** (`https://api.groq.com/openai/v1` via OpenAI-compatible JSON over HTTPS with model discovery & connection testing), `RemoteFastAPIProvider`, or OpenAI only when an API key is configured **and** persisted `cloud_consent_granted` is explicitly enabled (API request overrides like `allow_remote=true` cannot bypass persisted consent).
- **`auto` / `hybrid`:** Checks Ollama availability + `CapabilityDetectionService` host RAM/CPU/GPU suitability, runs locally when suitable, and falls back cleanly before the first streamed token only when `cloud_consent_granted` is enabled. Never switches providers mid-stream after tokens have been yielded.

### 2.6 Background Processing & Windows Compatibility (`workers/`, `monitoring/`)
- **Development Stack:** Docker Compose runs `pgvector/pgvector:pg16` and `redis:7-alpine`. FastAPI and the Celery worker run locally in Python 3.12 `.venv`.
- **Windows Celery Decision:** Native Celery `prefork` does not work on Windows. During Windows development, Celery runs with `--pool=solo` (or `--pool=threads` for I/O tasks) inside the local Windows `.venv`, giving direct, controlled access to authorized Windows directories without mounting `C:\` into Docker. In Phase 11 packaging, an embedded/sidecar worker process strategy will ensure users do not run manual terminal commands.
- **Watchdog Sync (`monitoring/`):** Monitors authorized folders for create/modify/delete/rename/move events with debouncing, duplicate suppression, atomic chunk/embedding replacement on update, and periodic hash reconciliation.

---

## 3. Data Flow Summary

1. **Index Flow:** Authorized Folder -> `file_scanner` (hash check) -> Celery Job -> `extraction` -> `preprocessing` -> `chunking` -> `embeddings` -> PostgreSQL (`documents`, `document_chunks`, `embeddings`) inside transaction.
2. **Query Flow:** User Question -> Auth & Validation -> Keyword FTS + `pgvector` Search -> RRF -> Cross-Encoder Rerank -> Top-K Evidence -> AI Provider (Ollama / consented OpenAI) -> Grounded Answer + Citations + Conversation Persistence.
