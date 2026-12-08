"""Actual live integration tests for Phase 8 Watchdog monitoring, incremental sync, and reconciliation."""

from pathlib import Path
import time

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.monitoring.watcher import FolderWatcherManager


def _wait_until(predicate, *, timeout: float = 8.0, interval: float = 0.2) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def test_phase8_watchdog_incremental_sync_move_delete_and_reconcile(tmp_path: Path) -> None:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    folder = tmp_path / "watched_docs"
    folder.mkdir()

    source_id: str | None = None
    watcher = FolderWatcherManager(debounce_seconds=0.25, dispatch_mode="inline")

    with TestClient(app) as client:
        try:
            # 1. Auth enforcement on monitoring endpoints
            assert client.get("/api/v1/monitoring/status").status_code == 401
            assert client.post("/api/v1/monitoring/start").status_code == 401
            assert client.post("/api/v1/monitoring/reconcile", json={"run_async": False}).status_code == 401

            # 2. Authorize folder and verify monitoring API lifecycle
            src_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder), "name": "Phase 8 Watchdog Source", "auto_sync": True},
                headers=headers,
            )
            assert src_resp.status_code == 201
            source_id = src_resp.json()["id"]

            api_start = client.post("/api/v1/monitoring/start", headers=headers)
            assert api_start.status_code == 200
            assert api_start.json()["running"] is True
            assert any(s["source_id"] == source_id for s in api_start.json()["watched_sources"])

            api_stop = client.post("/api/v1/monitoring/stop", headers=headers)
            assert api_stop.status_code == 200
            assert api_stop.json()["running"] is False

            # 3. Start inline Watchdog observer for real-time incremental indexing verification
            status_state = watcher.start()
            assert status_state["running"] is True
            assert any(s["source_id"] == source_id for s in status_state["watched_sources"])

            # 3a. Create file -> Watchdog detects and indexes incrementally
            note_file = folder / "compliance.txt"
            note_file.write_text(
                "# Compliance Policy\n\nInitial version mentions legacy retention of 2 years.",
                encoding="utf-8",
            )

            def _has_indexed_chunks() -> bool:
                docs_body = client.get(
                    f"/api/v1/documents?source_id={source_id}",
                    headers=headers,
                ).json()
                if docs_body["total"] != 1:
                    return False
                doc_id = docs_body["items"][0]["id"]
                chunk_rows = client.get(
                    f"/api/v1/documents/{doc_id}/chunks",
                    headers=headers,
                ).json()
                return len(chunk_rows) >= 1 and bool(chunk_rows[0]["has_embedding"])

            assert _wait_until(_has_indexed_chunks, timeout=12.0)
            docs = client.get(f"/api/v1/documents?source_id={source_id}", headers=headers).json()
            doc_id = docs["items"][0]["id"]
            chunks = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers).json()
            assert len(chunks) >= 1
            assert chunks[0]["has_embedding"] is True

            # 3b. Modify file -> Watchdog replaces chunks/vectors atomically (zero stale text)
            note_file.write_text(
                "# Compliance Policy\n\nUpdated audit retention period is 7 years for invoices.",
                encoding="utf-8",
            )
            assert _wait_until(
                lambda: any(
                    "7 years" in c["content"]
                    for c in client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers).json()
                )
            )
            updated_chunks = client.get(
                f"/api/v1/documents/{doc_id}/chunks", headers=headers
            ).json()
            assert not any("legacy retention of 2 years" in c["content"] for c in updated_chunks)

            # 3c. Rename/move file -> old record removed, new file indexed
            renamed_file = folder / "compliance_v2.txt"
            note_file.rename(renamed_file)
            assert _wait_until(
                lambda: [
                    d["file_name"]
                    for d in client.get(
                        f"/api/v1/documents?source_id={source_id}",
                        headers=headers,
                    ).json()["items"]
                ]
                == ["compliance_v2.txt"]
            )

            # 3d. Delete file -> Watchdog removes document and cascades chunks/embeddings
            renamed_file.unlink()
            assert _wait_until(
                lambda: client.get(
                    f"/api/v1/documents?source_id={source_id}",
                    headers=headers,
                ).json()["total"]
                == 0
            )

            # 4. Pause/resume & periodic reconciliation for offline changes
            assert client.post(f"/api/v1/sources/{source_id}/pause", headers=headers).status_code == 200
            watcher.refresh_watches()
            assert not any(s["source_id"] == source_id for s in watcher.status()["watched_sources"])

            offline_file = folder / "offline_added.txt"
            offline_file.write_text(
                "# Offline Change\n\nAdded while source monitoring was paused.",
                encoding="utf-8",
            )
            time.sleep(0.4)
            assert (
                client.get(f"/api/v1/documents?source_id={source_id}", headers=headers).json()["total"]
                == 0
            )

            assert client.post(f"/api/v1/sources/{source_id}/resume", headers=headers).status_code == 200
            reconcile_1 = client.post(
                "/api/v1/monitoring/reconcile",
                json={"run_async": False},
                headers=headers,
            )
            assert reconcile_1.status_code == 202
            rec1_body = reconcile_1.json()
            assert rec1_body["status"] == "completed"
            assert rec1_body["sources_reconciled"] >= 1
            assert (
                client.get(f"/api/v1/documents?source_id={source_id}", headers=headers).json()["total"]
                == 1
            )

            # Re-running reconciliation skips unchanged files by SHA-256 hash
            reconcile_2 = client.post(
                "/api/v1/monitoring/reconcile",
                json={"run_async": False},
                headers=headers,
            )
            assert reconcile_2.status_code == 202
            source_summary = next(
                r for r in reconcile_2.json()["results"] if r["source_id"] == source_id
            )
            assert source_summary["skipped_unchanged"] == 1
        finally:
            watcher.stop()
            client.post("/api/v1/monitoring/stop", headers=headers)
            if source_id is not None:
                client.delete(f"/api/v1/sources/{source_id}", headers=headers)
