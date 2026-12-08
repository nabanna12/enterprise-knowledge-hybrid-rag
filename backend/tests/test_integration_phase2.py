"""Actual integration tests for Phase 2 against live PostgreSQL, pgvector, Redis, and FastAPI."""

import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import SessionLocal, engine, initialize_default_records
from app.main import app
from app.models import (
    Document,
    DocumentChunk,
    Embedding,
    KnowledgeSource,
    ModelConfig,
    Organization,
    User,
)

EXPECTED_TABLES = {
    "users",
    "organizations",
    "knowledge_sources",
    "documents",
    "document_chunks",
    "embeddings",
    "conversations",
    "messages",
    "citations",
    "ingestion_jobs",
    "model_configs",
    "audit_logs",
}


def test_health_endpoints_live_dependencies() -> None:
    settings = get_settings()
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["components"]["api"]["status"] == "up"
        assert body["components"]["postgres"]["status"] == "up"
        assert body["components"]["pgvector"]["status"] == "up"
        assert body["components"]["redis"]["status"] == "up"

        # Detailed endpoint must enforce local API auth
        unauth = client.get("/api/v1/health/detailed")
        assert unauth.status_code == 401

        auth = client.get(
            "/api/v1/health/detailed",
            headers={"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"},
        )
        assert auth.status_code == 200
        detail = auth.json()
        assert detail["ai_mode"] == settings.AI_MODE
        assert detail["embedding_dimension"] == 384
        assert detail["openai_consent_granted"] is False


def test_all_12_tables_and_idempotent_seed_exist() -> None:
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    missing = EXPECTED_TABLES - existing_tables
    assert not missing, f"Missing expected tables: {missing}"

    with SessionLocal() as db:
        initialize_default_records(db)
        initialize_default_records(db)

        orgs = db.execute(select(Organization).where(Organization.slug == "local-workspace")).scalars().all()
        users = db.execute(select(User).where(User.username == "local-user")).scalars().all()
        configs = db.execute(select(ModelConfig).where(ModelConfig.is_active.is_(True))).scalars().all()

        assert len(orgs) == 1
        assert len(users) == 1
        assert len(configs) == 1
        assert configs[0].embedding_dimension == 384


def test_pgvector_insert_similarity_and_cascade_delete() -> None:
    with SessionLocal() as db:
        org = db.execute(select(Organization).where(Organization.slug == "local-workspace")).scalar_one()
        unique_folder = f"C:\\__test_phase2_{uuid.uuid4().hex}"
        source = KnowledgeSource(
            organization_id=org.id,
            name="Phase 2 Test Source",
            folder_path=unique_folder,
        )
        db.add(source)
        db.flush()

        doc = Document(
            knowledge_source_id=source.id,
            file_name="sample.txt",
            file_path=f"{unique_folder}\\sample.txt",
            file_extension=".txt",
            file_size_bytes=128,
            file_hash="abc123",
            extraction_status="completed",
        )
        db.add(doc)
        db.flush()

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content="Enterprise Knowledge AI hybrid search verification text.",
            token_count=8,
            page_number=1,
        )
        db.add(chunk)
        db.flush()

        vec = [0.0] * 384
        vec[0] = 1.0
        emb = Embedding(
            chunk_id=chunk.id,
            model_name="BAAI/bge-small-en-v1.5",
            model_version="1.0",
            dimension=384,
            embedding=vec,
        )
        db.add(emb)
        db.commit()

        # Verify cosine similarity query via pgvector <=> operator
        dist = db.execute(
            text("SELECT embedding <=> CAST(:q AS vector) FROM embeddings WHERE id = :eid"),
            {"q": str(vec), "eid": str(emb.id)},
        ).scalar_one()
        assert dist == pytest.approx(0.0, abs=1e-6)

        # Cascade delete KnowledgeSource -> Document -> DocumentChunk -> Embedding
        doc_id = doc.id
        chunk_id = chunk.id
        emb_id = emb.id
        db.delete(source)
        db.commit()

        assert db.get(Document, doc_id) is None
        assert db.get(DocumentChunk, chunk_id) is None
        assert db.get(Embedding, emb_id) is None


def test_embedding_dimension_check_constraint_enforced() -> None:
    with SessionLocal() as db:
        org = db.execute(select(Organization).where(Organization.slug == "local-workspace")).scalar_one()
        unique_folder = f"C:\\__test_dim_{uuid.uuid4().hex}"
        source = KnowledgeSource(
            organization_id=org.id,
            name="Dim Constraint Test",
            folder_path=unique_folder,
        )
        db.add(source)
        db.flush()
        doc = Document(
            knowledge_source_id=source.id,
            file_name="dim.txt",
            file_path=f"{unique_folder}\\dim.txt",
            file_extension=".txt",
            file_size_bytes=10,
            file_hash="hashdim",
        )
        db.add(doc)
        db.flush()
        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            content="dimension constraint",
            token_count=2,
        )
        db.add(chunk)
        db.flush()

        bad_emb = Embedding(
            chunk_id=chunk.id,
            model_name="wrong-model",
            model_version="1.0",
            dimension=768,
            embedding=[0.1] * 384,
        )
        db.add(bad_emb)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Clean up outer uncommitted or committed objects if needed
        existing = db.execute(
            select(KnowledgeSource).where(KnowledgeSource.folder_path == unique_folder)
        ).scalar_one_or_none()
        if existing is not None:
            db.delete(existing)
            db.commit()


def test_missing_job_returns_structured_404() -> None:
    settings = get_settings()
    with TestClient(app) as client:
        resp = client.get(
            f"/api/v1/system/jobs/{uuid.uuid4()}",
            headers={"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"},
        )
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"]["code"] == "resource_not_found"
