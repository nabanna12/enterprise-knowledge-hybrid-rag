# Testing Strategy

Testing follows strict verification discipline across all 11 phases:

1. **Syntax & Static Checks:** Python `compileall`, TypeScript `tsc --noEmit`, Rust `cargo check`.
2. **Unit Tests (`pytest` / Vitest):** Isolated verification of path validation, extractors, chunkers, RRF scoring, prompt-injection delimiters, and UI components.
3. **Mocked Integration Tests:** Clearly labeled separately from live integration tests (e.g., mocked OpenAI responses when offline or without API key).
4. **Actual Integration Tests (`pytest` + `httpx`):** Live FastAPI + PostgreSQL (`pgvector`) + Redis + Celery worker + local SentenceTransformers + Ollama inference.
5. **End-to-End Tests (`Playwright` + Tauri):** Automated desktop UI flows and the 23-step Final Acceptance Test checklist.

All test results are recorded honestly in [../TEST_REPORT.md](../TEST_REPORT.md) with clear separation between unit, mocked, and live integration results.
