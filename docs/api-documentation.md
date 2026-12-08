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
- `DELETE /api/v1/documents/{document_id}` — Remove document from index without modifying file on disk.

---

## Upcoming Endpoints (Phases 4–8)

- `/api/v1/search` — Keyword, semantic, and hybrid RRF + cross-encoder search (Phase 5).
- `/api/v1/chat` & `/api/v1/conversations` — RAG Q&A and conversation history (Phase 6).
- `/api/v1/settings` — AI mode, model selection, and privacy consent controls (Phase 7).
