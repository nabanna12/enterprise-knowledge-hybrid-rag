# Test Report

**Project:** Enterprise Knowledge AI  
**Last Updated:** 2026-12-08  

## Summary by Test Category

- **Phase 1 Initialization & Syntax Checks:** **PASSED** (`compileall`, Python stub imports, `desktop/package.json` JSON validation, and Git initialization verified).
- **Phase 2 Unit Tests:** **6/6 PASSED** (`backend/tests/test_unit_security.py`).
- **Phase 2 Mocked Integration Tests:** None used (all Phase 2 integration tests ran against real Docker PostgreSQL + Redis + Celery).
- **Phase 2 Actual Integration Tests:** **5/5 PASSED** (`backend/tests/test_integration_phase2.py`) + **Live Uvicorn & Celery `--pool=solo` Roundtrip PASSED**.
- **End-to-End Acceptance Tests (23 Tests):** Not started (Phase 10–12).

---

## Phase 2 Verification Log

### 1. Automated `pytest -v` Suite (11/11 Passed in 3.87s)

**Unit Tests (`backend/tests/test_unit_security.py`):**
- `test_resolve_authorized_path_allows_nested_file` — **PASSED**
- `test_resolve_authorized_path_blocks_traversal` — **PASSED**
- `test_resolve_authorized_path_blocks_relative_and_null_byte` — **PASSED**
- `test_wrap_untrusted_evidence_delimiters` — **PASSED**
- `test_secret_redaction_filter_masks_tokens_and_urls` — **PASSED**
- `test_settings_defaults_local_first` — **PASSED**

**Actual Integration Tests (`backend/tests/test_integration_phase2.py`, live `entka-postgres` + `entka-redis`):**
- `test_health_endpoints_live_dependencies` — **PASSED** (verified `/api/v1/health` 200 OK, auth enforcement 401 on `/api/v1/health/detailed`, and 200 OK with bearer token)
- `test_all_12_tables_and_idempotent_seed_exist` — **PASSED** (verified all 12 tables and non-destructive idempotent startup seed)
- `test_pgvector_insert_similarity_and_cascade_delete` — **PASSED** (verified 384-dim `Vector` insert, cosine distance `<=>`, and cascade delete)
- `test_embedding_dimension_check_constraint_enforced` — **PASSED** (verified DB rejects `dimension != 384`)
- `test_missing_job_returns_structured_404` — **PASSED**

### 2. Live Uvicorn + Celery Windows `--pool=solo` Roundtrip
- Started `celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=INFO` and `uvicorn app.main:app --host 127.0.0.1 --port 18000`.
- `GET /api/v1/health` returned `status: "ok"` (`api`, `postgres`, `pgvector`, `redis` all `up`).
- `POST /api/v1/system/worker-ping` dispatched task `f651caf6-deb5-4682-9c17-9de87402a8a4`, executed by `celery@DESKTOP-G6JKLUN` in `0.188s`, updating `IngestionJob` `8461bcbe-2d1c-47b3-86f0-f867e4fed16c` in PostgreSQL to `completed` with `result_summary.status == "pong"`.
- `GET /api/v1/system/jobs/8461bcbe-2d1c-47b3-86f0-f867e4fed16c` confirmed `status: "completed"`.

### 3. Resolved Defects During Phase 2
1. **Editable Build Failure (`pyproject.toml`):** `readme = "../README.md"` failed setuptools path-containment check; removed parent-relative `readme` and configured `[tool.setuptools.packages.find]`.
2. **Windows Port Bind Permission Error (`5433`):** Binding PostgreSQL to `127.0.0.1:5433` failed with Windows socket access error; moved PostgreSQL host port to `127.0.0.1:15432` and kept Redis on `127.0.0.1:6380`.
3. **Celery/Kombu/Redis Version Mismatch:** Unpinned `kombu==5.7.0` required `redis>=6.4.0` while `celery==5.4.0` required `redis<6.0.0`, causing `kombu.exceptions.VersionMismatch` on live task dispatch. Resolved by pinning `kombu==5.4.2`, `celery[redis]==5.4.0`, and `redis==5.2.1` in `backend/pyproject.toml`.

---

## Phase 1 Verification Log
- `compileall -q backend\app` -> **PASSED** (`exit 0`)
- Backend stub imports -> **PASSED**
- `desktop/package.json` validation -> **PASSED**
- Git commit `20bc8e8` -> **PASSED**
