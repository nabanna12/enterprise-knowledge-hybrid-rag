# API Documentation

**Base URL (Development):** `http://127.0.0.1:8000` (OpenAPI Swagger UI at `/docs`)  
**Authentication:** Protected endpoints require `Authorization: Bearer <LOCAL_API_AUTH_TOKEN>` or `X-API-Token: <LOCAL_API_AUTH_TOKEN>`.

---

## Implemented Endpoints (Phase 2)

### `GET /api/v1/health`
- **Auth:** Public (localhost readiness probe).
- **Response (`200 OK` or `503 Service Unavailable`):** Returns overall status (`ok` / `degraded`) and component status for `api`, `postgres`, `pgvector`, and `redis`.

### `GET /api/v1/health/detailed`
- **Auth:** Required (`LOCAL_API_AUTH_TOKEN`).
- **Response (`200 OK`):** Includes all component statuses plus non-secret runtime settings (`ai_mode`, `embedding_model`, `embedding_dimension`, `openai_consent_granted`, `openai_key_configured`).

### `POST /api/v1/system/worker-ping`
- **Auth:** Required (`LOCAL_API_AUTH_TOKEN`).
- **Body:** `{"message": "ping", "wait_seconds": 5.0}`
- **Response (`202 Accepted`):** Creates an `IngestionJob`, dispatches `app.workers.tasks.ping_worker` to Celery/Redis, and returns the serialized `IngestionJobResponse`.

### `GET /api/v1/system/jobs/{job_id}`
- **Auth:** Required (`LOCAL_API_AUTH_TOKEN`).
- **Response (`200 OK` / `404 Not Found`):** Returns the current `IngestionJobResponse` from PostgreSQL.

---

## Implemented Endpoints (Phase 3)

### Knowledge Sources (`/api/v1/sources`)
- `GET /api/v1/sources` — List all authorized local folders and document counts.
- `POST /api/v1/sources` — Authorize an absolute local folder path (`409` if duplicate).
- `GET /api/v1/sources/{source_id}` — Get source details.
- `PATCH /api/v1/sources/{source_id}` — Update name, `is_enabled`, `is_paused`, or `auto_sync`.
- `POST /api/v1/sources/{source_id}/pause` & `POST /api/v1/sources/{source_id}/resume` — Pause/resume indexing.
- `POST /api/v1/sources/{source_id}/scan` — Trigger scan & extraction (`run_async: true` dispatches Celery task; `run_async: false` executes inline).
- `DELETE /api/v1/sources/{source_id}` — Remove source and cascade-delete its indexed records.

### Documents (`/api/v1/documents`)
- `GET /api/v1/documents` — Browse & filter indexed documents (`source_id`, `extension`, `extraction_status`, `q`, `limit`, `offset`).
- `GET /api/v1/documents/{document_id}` — Get document metadata & extraction status.
- `GET /api/v1/documents/{document_id}/preview` — Read-only page-by-page preview (`max_pages` query param).
- `GET /api/v1/documents/{document_id}/chunks` — List indexed chunks and `pgvector` embedding metadata (Phase 4).
- `POST /api/v1/documents/{document_id}/reindex` — Re-extract, re-chunk, and re-embed a single document atomically (Phase 4).
- `DELETE /api/v1/documents/{document_id}` — Remove document from index without modifying file on disk.

---

## Implemented Endpoints (Phase 5)

### Search (`/api/v1/search`)
- `POST /api/v1/search` — Execute `keyword`, `semantic`, or `hybrid` (RRF + `CrossEncoder` reranking) retrieval with optional `source_ids`, `file_extensions`, `date_from`, and `date_to` filters.
- `GET /api/v1/search` — Query-parameter convenience endpoint (`q`, `mode`, `top_k`, `use_reranker`, `source_id`, `extension`).

---

## Implemented Endpoints (Phase 6)

### RAG Chat (`/api/v1/chat`)
- `POST /api/v1/chat` — Execute grounded hybrid RAG (`hybrid`, `keyword`, or `semantic`) with prompt-injection isolation (`<untrusted_document_excerpt>`), evidence-sufficiency refusal (`grounding_guard`), local Ollama generation (`BaseAIProvider`), inline `[1]`/`[2]` source citations, and conversation persistence.

### Conversations (`/api/v1/conversations`)
- `GET /api/v1/conversations` — List persisted RAG conversations ordered by most recently updated.
- `POST /api/v1/conversations` — Create a new conversation session.
- `GET /api/v1/conversations/{conversation_id}` — Get conversation detail with chronological messages and attached citations.
- `PATCH /api/v1/conversations/{conversation_id}` — Rename a conversation.
- `DELETE /api/v1/conversations/{conversation_id}` — Delete a conversation and cascade-remove its messages and citations.

---

## Implemented Endpoints (Phase 7)

### AI Settings, Windows Credential Manager Secrets & Provider Health (`/api/v1/settings`)
- `GET /api/v1/settings` — Return active `ai_mode` (`local`, `cloud`, `server`, `auto`, plus legacy aliases `local_only`, `cloud_only`, `hybrid`), `cloud_provider` (`groq` | `remote` | `openai`), `groq_base_url`, `groq_model` (default `openai/gpt-oss-20b`), `groq_enabled`, masked `groq_key_configured` boolean (never exposes raw API keys), `groq_model_retired`, `groq_model_available`, `recommended_groq_model`, `available_groq_models`, `secret_storage` backend status (`WinVaultKeyring`), `last_cloud_test`, chunking settings, and live provider health.
- `PATCH /api/v1/settings` — Update AI mode, cloud provider, models (rejects retired/unlisted Groq models with HTTP `400 groq_model_unavailable`), HTTPS `groq_base_url`, chunking settings, or persisted `cloud_consent_granted` (rejects `cloud`/`cloud_only`/`server` without explicit consent or configured key and records non-sensitive `AuditLog` events).
- `PUT /api/v1/settings/providers/groq/api-key` — Save or replace the Groq API key strictly inside **Windows Credential Manager** (`keyring`). Never returns the key value. Fails cleanly with HTTP `503` if secure storage is unavailable (never falls back to plaintext).
- `DELETE /api/v1/settings/providers/groq/api-key` — Remove the stored Groq API key from Windows Credential Manager and disable `groq_enabled`.
- `POST /api/v1/settings/providers/groq/test` — Test Groq HTTPS connectivity and key authentication via `GET /models` using stored credentials.
- `GET /api/v1/settings/providers/groq/models` — Fetch available Groq models (`id`, `owned_by`, `context_window`) from `GET /models`.
- `POST /api/v1/settings/providers/groq/reconcile` — Reconcile a retired or unavailable persisted Groq model in PostgreSQL `ModelConfig` using the verified `/models` inventory (selecting `openai/gpt-oss-20b` only when returned by `/models`).
- `POST /api/v1/settings/providers/ollama/test` — Test local Ollama connectivity and return installed model inventory.
- `GET /api/v1/settings/providers/health` — Live Ollama health + local model list, Groq, OpenAI configuration status, and Remote FastAPI server health status.

---

## Implemented Endpoints (Dual-Mode Inference Upgrade)

### Unified Inference, Capabilities & Diagnostics (`/api/v1/inference`)
- `POST /api/v1/inference/generate` — Unified RAG inference endpoint accepting `query`, `mode` (`local` | `server` | `auto` + legacy aliases), `stream` (`true` for SSE `meta` / `token` / `citations` / `done` / `interrupted` / `error` frames, `false` for JSON), `allow_remote`, `allow_local_fallback`, `conversation_id`, `retrieval_mode`, `top_k`, `filters`, and optional `request_id` (idempotency). Enforces strict pre-first-token-only streaming fallback.
- `GET /api/v1/inference/capabilities` — Inspect host OS, CPU cores, free/total RAM, GPU availability (`nvidia-smi`), local Ollama availability, installed/loaded models, RAM suitability verdict, and live local + remote provider health.
- `GET /api/v1/inference/diagnostics` — Return non-sensitive operational metrics (`total_requests`, `timeout_count`, `fallback_count`, `failure_count`, stage latency averages), circuit breaker states (`local`/`server`), HTTPS & optional AES-256-GCM encryption posture, and hardware capability snapshot. Never returns prompts, document excerpts, or secrets.

---

## Implemented Endpoints (Phase 8)

### File Monitoring & Reconciliation (`/api/v1/monitoring`)
- `GET /api/v1/monitoring/status` — Return Watchdog monitor running state, watched folders, debounce window, pending event count, and dispatched event counters.
- `POST /api/v1/monitoring/start` — Start the Watchdog observer and watch all enabled, unpaused `auto_sync` knowledge sources.
- `POST /api/v1/monitoring/stop` — Stop the Watchdog observer and cancel pending debounced events.
- `POST /api/v1/monitoring/refresh` — Synchronize Watchdog folder watches with current `knowledge_sources` state.
- `POST /api/v1/monitoring/reconcile` — Run or queue SHA-256 hash & deletion reconciliation across all enabled `auto_sync` sources.
