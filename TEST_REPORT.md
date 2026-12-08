# Test Report

**Project:** Enterprise Knowledge AI  
**Last Updated:** 2026-12-08  

## Summary by Test Category

- **Phase 1 Initialization & Syntax Checks:** **PASSED** (`compileall`, Python stub imports, `desktop/package.json` validation, Git initialization).
- **Phase 2 Unit & Integration Tests:** **11/11 PASSED** + Live Uvicorn & Celery `--pool=solo` worker-ping roundtrip **PASSED**.
- **Phase 3 Unit Tests:** **6/6 PASSED** (`backend/tests/test_unit_phase3_extraction.py`) — real PDF, DOCX, TXT, CSV, XLSX, PPTX, scanned PDF OCR, image OCR, encrypted/corrupted/empty/binary edge cases, and SHA-256 non-modification verification.
- **Phase 3 Mocked Integration Tests:** None used.
- **Phase 3 Actual Integration Tests:** **1/1 multi-step suite PASSED** (`backend/tests/test_integration_phase3.py`) + **Live Async Celery `--pool=solo` Scan & Preview PASSED** (18/18 total `pytest` suite passing).
- **End-to-End Acceptance Tests (23 Tests):** Not started (Phase 10–12).

---

## Phase 3 Verification Log

### 1. Automated `pytest -v` Suite (18/18 Passed in 8.96s)

**Phase 3 Unit Tests (`backend/tests/test_unit_phase3_extraction.py`):**
- `test_extract_pdf_pages_metadata_and_original_unchanged` — **PASSED** (verified 2-page PDF text, metadata, and identical before/after SHA-256)
- `test_extract_password_protected_and_corrupted_pdf` — **PASSED** (clean `failed` status without crashing)
- `test_extract_docx_headings_tables_and_corrupted` — **PASSED** (ordered headings, table rows, core properties, corrupted archive handling)
- `test_extract_txt_csv_xlsx_pptx_and_edge_cases` — **PASSED** (TXT/MD headings, empty file, binary-in-txt rejection, CSV, 2-sheet XLSX, PPTX slides+tables+notes)
- `test_ocr_image_and_scanned_pdf` — **PASSED** (live Tesseract `5.4.0` OCR on PNG image and zero-text-layer scanned PDF)
- `test_file_scanner_ignores_temp_and_unsupported` — **PASSED** (skips `~$*.docx`, `Thumbs.db`, and `.exe`)

**Phase 3 Actual Integration Tests (`backend/tests/test_integration_phase3.py`, live PostgreSQL):**
- `test_phase3_sources_scan_browse_preview_pause_and_cleanup` — **PASSED** (path validation, 409 duplicate check, PDF/DOCX/TXT/XLSX + corrupted PDF scan, filtering, read-only preview, pause/resume, file deletion sync, cascade cleanup)

### 2. Live Uvicorn + Celery Windows `--pool=solo` Async Scan
- Started `celery -A app.workers.celery_app:celery_app worker --pool=solo` and `uvicorn app.main:app --port 18001`.
- `POST /api/v1/sources` authorized temporary folder -> `POST /api/v1/sources/{id}/scan` (`run_async: true`) executed `scan_and_extract_source` in `0.266s` (`status: completed`, `extracted: 1`).
- `GET /api/v1/documents` and `GET /api/v1/documents/{id}/preview` returned the extracted Markdown heading and body text cleanly.

---

## Phase 2 Verification Log
- `pytest -v` (11/11 passed), live Uvicorn + Celery `worker-ping` roundtrip passed.
- Resolved defects: `pyproject.toml` editable path fix, Windows port `15432`, `kombu==5.4.2` / `celery[redis]==5.4.0` alignment.
