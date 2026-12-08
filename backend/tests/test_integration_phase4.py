"""Actual integration tests for Phase 4 chunking, local embeddings, and pgvector storage."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import SessionLocal
from app.main import app
from app.repositories.chunks import ChunkEmbeddingRepository
from app.services.embeddings.embedder import get_embedding_service


def test_phase4_end_to_end_chunking_embeddings_pgvector_and_reindex(tmp_path: Path) -> None:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    folder = tmp_path / "phase4_docs"
    folder.mkdir()
    doc_path = folder / "rag_architecture.txt"
    doc_path.write_text(
        "# Hybrid RAG Overview\n\n"
        "Enterprise Knowledge AI uses PostgreSQL pgvector for semantic similarity search "
        "and PostgreSQL tsvector full-text search for exact keyword matching.\n\n"
        "# Security Policy\n\n"
        "All document embeddings are generated locally on CPU using BAAI/bge-small-en-v1.5 "
        "without transmitting private files to cloud providers.",
        encoding="utf-8",
    )

    source_id: str | None = None
    with TestClient(app) as client:
        try:
            src_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder), "name": "Phase 4 Test Source"},
                headers=headers,
            )
            assert src_resp.status_code == 201
            source_id = src_resp.json()["id"]

            # 1. Scan + extract + clean + chunk + embed + pgvector insert
            scan_resp = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert scan_resp.status_code == 202
            job = scan_resp.json()
            assert job["status"] == "completed"
            assert job["result_summary"]["extracted"] == 1
            assert job["result_summary"]["chunks_created"] >= 1
            assert job["result_summary"]["embeddings_created"] == job["result_summary"]["chunks_created"]

            # 2. Verify chunks & embedding metadata via API
            docs_resp = client.get(f"/api/v1/documents?source_id={source_id}", headers=headers).json()
            assert docs_resp["total"] == 1
            doc_id = docs_resp["items"][0]["id"]

            chunks_resp = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers)
            assert chunks_resp.status_code == 200
            chunks = chunks_resp.json()
            assert len(chunks) >= 1
            assert all(ch["has_embedding"] is True for ch in chunks)
            assert all(ch["embedding_dimension"] == 384 for ch in chunks)
            assert all(ch["embedding_model"] == settings.EMBEDDING_MODEL_NAME for ch in chunks)

            # 3. Verify vector similarity search directly against pgvector using query embedding
            embedder = get_embedding_service()
            query_vec = embedder.embed_query("How does pgvector semantic search work?")
            assert len(query_vec) == 384

            with SessionLocal() as db:
                hits = ChunkEmbeddingRepository(db).vector_similarity_search(
                    query_vector=query_vec,
                    top_k=3,
                    source_id=src_resp.json()["id"],
                )
                assert len(hits) >= 1
                top_chunk, top_doc, similarity = hits[0]
                assert top_doc.file_name == "rag_architecture.txt"
                assert similarity > 0.3

            # 4. Modify file and re-index -> old chunks/vectors replaced cleanly, no duplicates
            doc_path.write_text(
                "# Updated Policy\n\nNew content replacing previous guidelines completely.",
                encoding="utf-8",
            )
            reindex_resp = client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers)
            assert reindex_resp.status_code == 200
            assert reindex_resp.json()["chunks_created"] >= 1

            updated_chunks = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers).json()
            assert len(updated_chunks) == reindex_resp.json()["chunks_created"]
            assert any("Updated Policy" in c["content"] for c in updated_chunks)
            assert not any("BAAI/bge-small-en-v1.5" in c["content"] for c in updated_chunks)
        finally:
            if source_id is not None:
                client.delete(f"/api/v1/sources/{source_id}", headers=headers)
