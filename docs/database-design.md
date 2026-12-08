# Database Design

**Status:** Implemented in Phase 2 via SQLAlchemy 2.0 (`backend/app/models/`) and Alembic migration `7310a03a59df_initial_schema.py`.

## Planned Core Entities (PostgreSQL 16 + `pgvector`)

1. `organizations` — Logical workspace/tenant grouping (local default organization created during initialization).
2. `users` — Local user profile & preferences.
3. `knowledge_sources` — User-authorized local folder paths, sync settings, status, and last scan timestamps.
4. `documents` — File path, SHA-256 content hash, MIME/format type, size, page count, extraction status, error message, timestamps, FK to `knowledge_sources`.
5. `document_chunks` — Chunk index, cleaned text, token count, page number(s), section heading, metadata JSONB, `tsvector` column with GIN index for PostgreSQL Full-Text Search, FK to `documents` (cascade delete when document is re-indexed or deleted).
6. `embeddings` — `vector(384)` column (`pgvector` HNSW cosine index), `model_name`, `model_version`, `dimension`, FK to `document_chunks`.
7. `conversations` — Chat sessions, title, active AI mode, timestamps, FK to `users`.
8. `messages` — Role (`user` / `assistant` / `system`), content, model used, provider, token usage, latency, FK to `conversations`.
9. `citations` — Grounded evidence links (`message_id`, `document_id`, `chunk_id`, `page_number`, `relevance_score`, `excerpt`).
10. `ingestion_jobs` — Background Celery task tracking (`job_id`, `knowledge_source_id`, `status`, progress counters, error details, retry count).
11. `model_configs` — Active/available local & cloud model settings, chunking parameters, AI privacy mode (`local_only`, `cloud_only`, `hybrid`).
12. `audit_logs` — Security and operational audit trail (folder authorization, indexing, deletions, cloud consent changes, query provider routing).

## Integrity Rules

- All schema changes are managed exclusively via Alembic migrations (`backend/migrations/`).
- Application startup must verify connectivity and never drop, reset, or truncate tables.
- Cascading deletes apply cleanly from `knowledge_sources` -> `documents` -> `document_chunks` -> `embeddings` so stale vectors never persist after updates or deletions.
