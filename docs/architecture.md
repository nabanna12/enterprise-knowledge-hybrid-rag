# Architecture Documentation

See the root [ARCHITECTURE.md](../ARCHITECTURE.md) for the complete, canonical system architecture specification.

## Phase 1 Architectural Decisions Log

1. **Database & Vector Store:** PostgreSQL 16 with `pgvector` (`vector(384)`) + PostgreSQL `tsvector` GIN full-text search so structured metadata, transactional document updates, keyword search, and vector similarity coexist atomically without split-brain synchronization issues.
2. **Embedding Dimension Lock:** `BAAI/bge-small-en-v1.5` (`384` dimensions) chosen for CPU efficiency on an 8 GB RAM Windows host without a CUDA GPU. Mixing dimensions in a single `vector` column is prohibited and enforced in schema + service validation.
3. **Windows Worker Strategy:** Local Windows Python 3.12 Celery worker with `--pool=solo` during development (communicating with Dockerized Redis & PostgreSQL on `127.0.0.1`), avoiding unsafe `C:\` Docker volume mounts while preserving direct authorized folder access.
4. **Zero-Leak Security Boundary:** All secrets (`OPENAI_API_KEY`, `LOCAL_API_AUTH_TOKEN`) remain strictly backend-side; cloud transmission is blocked by default (`OPENAI_CONSENT_GRANTED=false`).
