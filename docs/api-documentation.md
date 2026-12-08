# API Documentation

**Status:** Planned in Phase 1 — Endpoints will be implemented and documented starting in Phase 2 (with live OpenAPI/Swagger at `http://127.0.0.1:8000/docs`).

## Planned API Groups

- `/api/v1/health` — Backend, PostgreSQL, pgvector, Redis, Celery, Ollama, and OpenAI health status (Phase 2 / Phase 7).
- `/api/v1/sources` — Authorize, list, update, pause/resume, sync, and remove local knowledge source folders (Phase 2 / Phase 3).
- `/api/v1/documents` — Browse indexed documents, inspect metadata/chunks, preview content, trigger re-index, or delete (Phase 3 / Phase 4).
- `/api/v1/search` — Keyword, semantic, and hybrid (RRF + cross-encoder reranked) search with folder/metadata filters (Phase 5).
- `/api/v1/chat` & `/api/v1/conversations` — RAG question answering, citations, conversation history management (Phase 6).
- `/api/v1/settings` — AI mode (`local_only` / `cloud_only` / `hybrid`), model selection, chunking config, privacy/consent controls (Phase 7).
- `/api/v1/jobs` — Background ingestion job status and Watchdog sync status (Phase 2 / Phase 8).
