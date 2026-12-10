"""Phase 2 tests for evaluation datasets, graded relevance labels, JSON I/O, and guardrails."""

from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest

from app.core.exceptions import AppError, ConflictError, ResourceNotFoundError
from app.services.evaluation.datasets import (
    QUERY_CATEGORIES,
    EvaluationDatasetService,
    InMemoryDatasetStore,
    JsonFileDatasetStore,
)


def test_dataset_crud_versioning_and_query_categories(tmp_path: Path) -> None:
    store = JsonFileDatasetStore(tmp_path / "eval_datasets.json")
    svc = EvaluationDatasetService(store=store)

    ds = svc.create_dataset(name="Enterprise Benchmark v1", description="HR & IT policies")
    assert ds.version == 1

    # Duplicate dataset name rejected
    with pytest.raises(ConflictError):
        svc.create_dataset(name="enterprise benchmark v1")

    doc_id = uuid.uuid4()
    chunk_id = uuid.uuid4()

    # Add queries across all 5 categories
    q_kw = svc.add_query(
        ds.id,
        query_text="annual leave carryover days",
        category="exact_keyword",
        expected_document_ids=[doc_id],
        notes="Exact HR wording",
    )
    assert q_kw.query_code == "Q01"
    assert q_kw.is_verified is True

    svc.add_query(ds.id, query_text="How are unused PTO days handled?", category="semantic_paraphrased")
    svc.add_query(ds.id, query_text="pgvector HNSW m=16 cosine index", category="technical")
    svc.add_query(ds.id, query_text="VPN MFA rotation and laptop loss SLA", category="multi_concept")
    q_unans = svc.add_query(ds.id, query_text="What is the office cafeteria menu?", category="unanswerable")
    assert q_unans.is_unanswerable is True

    reloaded = svc.get_dataset(ds.id)
    assert len(reloaded.queries) == 5
    assert reloaded.version == 6  # 1 initial + 5 added queries

    # Duplicate query text rejected
    with pytest.raises(ConflictError):
        svc.add_query(ds.id, query_text="  Annual leave   carryover days ", category="exact_keyword")

    # Unsupported category rejected
    with pytest.raises(AppError):
        svc.add_query(ds.id, query_text="Bad category", category="unknown")  # type: ignore[arg-type]

    # Graded relevance 0..3
    lbl = svc.upsert_relevance_label(
        ds.id,
        q_kw.id,
        chunk_id=chunk_id,
        document_id=doc_id,
        relevance_grade=3,
        notes="States 5 days carryover rule directly.",
    )
    assert lbl.relevance_grade == 3

    # Reject out-of-range grades
    with pytest.raises(AppError):
        svc.upsert_relevance_label(ds.id, q_kw.id, chunk_id=chunk_id, document_id=doc_id, relevance_grade=4)
    with pytest.raises(AppError):
        svc.upsert_relevance_label(ds.id, q_kw.id, chunk_id=chunk_id, document_id=doc_id, relevance_grade=-1)

    # Update grade to 2 without duplicating label row
    updated_lbl = svc.upsert_relevance_label(
        ds.id, q_kw.id, chunk_id=chunk_id, document_id=doc_id, relevance_grade=2
    )
    assert updated_lbl.id == lbl.id
    q_refetched = svc.get_dataset(ds.id).queries[0]
    assert len(q_refetched.relevance_labels) == 1
    assert q_refetched.relevance_grade_map()[chunk_id] == 2

    # Unanswerable query guardrail blocks positive relevance labels and category flip while positively labeled
    with pytest.raises(AppError, match="Unanswerable"):
        svc.upsert_relevance_label(
            ds.id, q_unans.id, chunk_id=uuid.uuid4(), document_id=doc_id, relevance_grade=1
        )
    with pytest.raises(AppError, match="unanswerable"):
        svc.update_query(ds.id, q_kw.id, category="unanswerable")

    # Delete label & delete query
    svc.delete_relevance_label(ds.id, q_kw.id, chunk_id)
    assert svc.get_dataset(ds.id).queries[0].relevance_labels == []
    svc.delete_query(ds.id, q_unans.id)
    assert len(svc.get_dataset(ds.id).queries) == 4


def test_suggested_queries_require_human_verification_and_json_roundtrip() -> None:
    svc = EvaluationDatasetService(store=InMemoryDatasetStore())
    ds = svc.create_dataset(name="Verification Dataset")
    doc_id = uuid.uuid4()
    chunk_id = uuid.uuid4()

    # Suggested query MUST remain is_verified=False even if caller attempts is_verified=True
    q_sugg = svc.add_query(
        ds.id,
        query_text="What does section 3 say about backups?",
        category="semantic_paraphrased",
        source="suggested",
        is_verified=True,
    )
    assert q_sugg.is_verified is False
    assert q_sugg.approved_for_benchmark is False
    assert svc.list_approved_queries(ds.id) == []

    # Validation highlights unverified query cleanly
    val_before = svc.validate_dataset(ds.id)
    assert val_before.verified_queries == 0
    assert val_before.unverified_queries == 1
    assert val_before.ready_for_benchmark is False

    # Explicit human verification + graded label unlocks benchmark approval
    svc.upsert_relevance_label(
        ds.id, q_sugg.id, chunk_id=chunk_id, document_id=doc_id, relevance_grade=2
    )
    svc.verify_query(ds.id, q_sugg.id, verified=True)
    approved = svc.list_approved_queries(ds.id)
    assert len(approved) == 1
    assert approved[0].approved_for_benchmark is True

    # JSON export / import roundtrip preserves grades, verification, and rejects bad schemas
    exported = svc.export_dataset_json(ds.id)
    assert exported["queries"][0]["relevance_labels"][0]["relevance_grade"] == 2

    reimported = svc.import_dataset_json(exported, name_override="Imported Copy")
    assert reimported.id != ds.id
    assert len(reimported.queries) == 1
    assert reimported.queries[0].relevance_grade_map()[chunk_id] == 2

    with pytest.raises(AppError, match="Invalid dataset import JSON"):
        svc.import_dataset_json({"name": "Broken", "queries": [{"query_text": "x", "category": "bad"}]})

    with pytest.raises(ResourceNotFoundError):
        svc.delete_dataset(uuid.uuid4())


def test_corpus_readiness_warnings_candidate_chunk_browse_and_suggestions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = EvaluationDatasetService(store=InMemoryDatasetStore())
    ds = svc.create_dataset(name="Corpus Inspection Set")
    doc_id = uuid.uuid4()
    chunk_id = uuid.uuid4()
    q = svc.add_query(ds.id, query_text="disaster recovery RTO", category="technical")
    svc.upsert_relevance_label(ds.id, q.id, chunk_id=chunk_id, document_id=doc_id, relevance_grade=3)

    # Empty corpus reports clear warning instead of fabricating readiness
    class EmptyFakeDb:
        def __init__(self, scalar_seq: list[int], rows: list | None = None) -> None:
            self._scalars = iter(scalar_seq)
            self._rows = rows or []

        def execute(self, stmt):
            val = next(self._scalars, 0)
            rows = self._rows
            return SimpleNamespace(scalar_one=lambda: val, all=lambda: rows)

    empty_report = svc.assess_corpus_readiness(EmptyFakeDb([0, 0, 0]))  # type: ignore[arg-type]
    assert empty_report.sufficient_for_evaluation is False
    assert any("No indexed enterprise documents" in w for w in empty_report.warnings)

    empty_suggestions, sugg_warnings = svc.suggest_candidate_queries(EmptyFakeDb([0, 0, 0]))  # type: ignore[arg-type]
    assert empty_suggestions == []
    assert sugg_warnings

    # Small valid corpus (< 10 docs) passes readiness cleanly and keeps suggestions unverified
    ready_report = svc.assess_corpus_readiness(EmptyFakeDb([3, 18, 18]))  # type: ignore[arg-type]
    assert ready_report.sufficient_for_evaluation is True
    assert ready_report.warnings == []

    fake_chunk = SimpleNamespace(
        id=chunk_id,
        chunk_index=0,
        content="The disaster recovery Recovery Time Objective (RTO) for tier-1 databases is 4 hours.",
        page_number=2,
        section_heading="Disaster Recovery Targets",
    )
    fake_doc = SimpleNamespace(id=doc_id, file_name="dr_plan.pdf")
    sugg_list, _ = svc.suggest_candidate_queries(
        EmptyFakeDb([1, 4, 4, 0], rows=[(fake_chunk, fake_doc)]),  # type: ignore[arg-type]
        max_suggestions=3,
    )
    assert len(sugg_list) == 1
    assert sugg_list[0].is_verified is False
    assert sugg_list[0].requires_human_verification is True
    assert "Disaster Recovery Targets" in sugg_list[0].query_text

    # Candidate chunk lookup reuses keyword_search/semantic_search and annotates existing grades
    from app.services.retrieval.models import RetrievedChunk
    from datetime import datetime, timezone

    hit = RetrievedChunk(
        chunk_id=chunk_id,
        document_id=doc_id,
        source_id=uuid.uuid4(),
        file_name="dr_plan.pdf",
        file_path="C:/docs/dr_plan.pdf",
        file_extension=".pdf",
        chunk_index=0,
        content=fake_chunk.content,
        token_count=16,
        page_number=2,
        section_heading="Disaster Recovery Targets",
        file_modified_at=datetime.now(timezone.utc),
        matched_by=["keyword"],
    )
    monkeypatch.setattr("app.services.evaluation.datasets.keyword_search", lambda *a, **k: [hit])
    monkeypatch.setattr("app.services.evaluation.datasets.semantic_search", lambda *a, **k: [hit])

    candidates = svc.find_candidate_chunks_for_labeling(
        EmptyFakeDb([], rows=[]),  # type: ignore[arg-type]
        query_text="disaster recovery RTO",
        dataset_id=ds.id,
        query_id=q.id,
        top_k=5,
    )
    assert len(candidates) == 1
    assert candidates[0].existing_grade == 3
    assert set(candidates[0].matched_by) == {"keyword", "semantic"}
    assert len(QUERY_CATEGORIES) == 5
