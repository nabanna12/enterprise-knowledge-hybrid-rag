"""Actual live integration tests for Phase 7 AI settings, consent guards, and hybrid routing."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def test_phase7_settings_consent_guards_provider_health_and_hybrid_local_rag(
    tmp_path: Path,
) -> None:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    folder = tmp_path / "phase7_docs"
    folder.mkdir()
    (folder / "backup_policy.txt").write_text(
        "# Backup Retention Policy\n\n"
        "Encrypted database snapshots are retained locally for 30 days.",
        encoding="utf-8",
    )

    source_id: str | None = None
    conversation_id: str | None = None
    original_settings: dict | None = None

    with TestClient(app) as client:
        try:
            # 1. Auth enforcement
            assert client.get("/api/v1/settings").status_code == 401
            assert client.patch("/api/v1/settings", json={"ai_mode": "hybrid"}).status_code == 401
            assert client.get("/api/v1/settings/providers/health").status_code == 401

            # 2. Read current settings & verify non-secret local-first defaults + live Ollama
            get_resp = client.get("/api/v1/settings", headers=headers)
            assert get_resp.status_code == 200
            initial = get_resp.json()
            original_settings = {
                "ai_mode": initial["ai_mode"],
                "local_llm_model": initial["local_llm_model"],
                "cloud_llm_model": initial["cloud_llm_model"],
                "cloud_consent_granted": initial["cloud_consent_granted"],
                "chunk_size_tokens": initial["chunk_size_tokens"],
                "chunk_overlap_tokens": initial["chunk_overlap_tokens"],
            }
            assert "openai_api_key" not in initial
            assert initial["providers"]["ollama"]["available"] is True
            assert any(
                m.startswith("llama3.2") for m in initial["providers"]["ollama_models"]
            )

            # 3. Validation & consent guards on PATCH /api/v1/settings
            bad_cloud = client.patch(
                "/api/v1/settings",
                json={"ai_mode": "cloud_only", "cloud_consent_granted": False},
                headers=headers,
            )
            assert bad_cloud.status_code == 403
            assert bad_cloud.json()["error"]["code"] == "cloud_consent_required"

            bad_chunk = client.patch(
                "/api/v1/settings",
                json={"chunk_size_tokens": 200, "chunk_overlap_tokens": 200},
                headers=headers,
            )
            assert bad_chunk.status_code == 400

            # 4. Switch to hybrid mode (without cloud consent) -> local primary remains active
            patch_resp = client.patch(
                "/api/v1/settings",
                json={"ai_mode": "hybrid", "cloud_consent_granted": False},
                headers=headers,
            )
            assert patch_resp.status_code == 200
            updated = patch_resp.json()
            assert updated["ai_mode"] == "hybrid"
            assert updated["cloud_consent_granted"] is False

            detailed = client.get("/api/v1/health/detailed", headers=headers)
            assert detailed.status_code == 200
            assert detailed.json()["ai_mode"] == "hybrid"

            # 5. Index test doc and verify cloud preference blocked without consent
            src_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder), "name": "Phase 7 Hybrid Source"},
                headers=headers,
            )
            assert src_resp.status_code == 201
            source_id = src_resp.json()["id"]

            scan_resp = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert scan_resp.status_code == 202
            assert scan_resp.json()["status"] == "completed"

            blocked_cloud_chat = client.post(
                "/api/v1/chat",
                json={
                    "query": "How long are database snapshots retained?",
                    "provider_preference": "cloud",
                    "filters": {"source_ids": [source_id]},
                },
                headers=headers,
            )
            assert blocked_cloud_chat.status_code == 403
            assert blocked_cloud_chat.json()["error"]["code"] == "cloud_consent_required"

            # 6. Auto hybrid routing uses live local Ollama as primary
            rag_resp = client.post(
                "/api/v1/chat",
                json={
                    "query": "How long are encrypted database snapshots retained locally?",
                    "provider_preference": "auto",
                    "top_k": 3,
                    "filters": {"source_ids": [source_id]},
                },
                headers=headers,
            )
            assert rag_resp.status_code == 200
            rag_data = rag_resp.json()
            conversation_id = rag_data["conversation_id"]
            assert rag_data["insufficient_evidence"] is False
            assert rag_data["provider_name"] == "ollama"
            assert rag_data["ai_mode"] == "hybrid"
            assert rag_data["route_reason"] == "hybrid_local_primary"
            assert "30" in rag_data["answer"]
            assert rag_data["citations"][0]["file_name_snapshot"] == "backup_policy.txt"
        finally:
            if conversation_id is not None:
                client.delete(f"/api/v1/conversations/{conversation_id}", headers=headers)
            if source_id is not None:
                client.delete(f"/api/v1/sources/{source_id}", headers=headers)
            if original_settings is not None:
                client.patch("/api/v1/settings", json=original_settings, headers=headers)
