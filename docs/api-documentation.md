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

## Upcoming Endpoints (Phases 3–8)

- `/api/v1/sources` — Knowledge source folder authorization and scan triggers (Phase 3).
- `/api/v1/documents` — Document browser, metadata, preview, and deletion (Phase 3 / Phase 4).
- `/api/v1/search` — Keyword, semantic, and hybrid RRF + cross-encoder search (Phase 5).
- `/api/v1/chat` & `/api/v1/conversations` — RAG Q&A and conversation history (Phase 6).
- `/api/v1/settings` — AI mode, model selection, and privacy consent controls (Phase 7).
