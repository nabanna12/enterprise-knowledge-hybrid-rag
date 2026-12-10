"""Authenticated REST endpoints for Live Query-Wise Search Comparison."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import DbSession, LocalAuthToken
from app.repositories.evaluation import SqlLiveComparisonStore
from app.repositories.operations import AuditLogRepository
from app.schemas.live_comparison import (
    LiveComparisonDetailResponse,
    LiveComparisonHistoryItemResponse,
    LiveComparisonLabelRequest,
    LiveComparisonRunRequest,
)
from app.services.evaluation.live_comparison import LiveSearchComparisonService
from app.services.evaluation.runner import SearchExecutor
from app.services.retrieval.hybrid import hybrid_search
from app.services.retrieval.models import RetrievalFilters

router = APIRouter(prefix="/search/compare", tags=["Live Search Comparison"])


def get_compare_search_executor() -> SearchExecutor:
    """FastAPI dependency returning retrieval callable (overridable in automated tests)."""
    return hybrid_search


def _service(db: Session, executor: SearchExecutor) -> LiveSearchComparisonService:
    return LiveSearchComparisonService(
        db=db,
        store=SqlLiveComparisonStore(db),
        search_executor=executor,
    )


@router.post("", response_model=LiveComparisonDetailResponse)
def execute_live_search_comparison(
    payload: LiveComparisonRunRequest,
    db: DbSession,
    _: LocalAuthToken,
    executor: SearchExecutor = Depends(get_compare_search_executor),
) -> LiveComparisonDetailResponse:
    """Execute Keyword, Semantic, and Hybrid (RRF + Rerank) sequentially on identical query & filters."""
    filters = RetrievalFilters(
        source_ids=payload.filters.source_ids,
        file_extensions=payload.filters.file_extensions,
        date_from=payload.filters.date_from,
        date_to=payload.filters.date_to,
    )
    res = _service(db, executor).execute_comparison(
        query=payload.query,
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        rrf_k=payload.rrf_k,
        filters=filters,
    )
    AuditLogRepository(db).record(
        action="search.compare.executed",
        resource_type="live_search_comparison",
        resource_id=str(res["id"]),
        details={
            "top_k": payload.top_k,
            "keyword_ms": res["methods"]["keyword"]["latency_ms"],
            "semantic_ms": res["methods"]["semantic"]["latency_ms"],
            "hybrid_ms": res["methods"]["hybrid"]["latency_ms"],
        },
    )
    return LiveComparisonDetailResponse.model_validate(res)


@router.get("", response_model=list[LiveComparisonHistoryItemResponse])
def list_live_search_comparisons(
    db: DbSession,
    _: LocalAuthToken,
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[LiveComparisonHistoryItemResponse]:
    """List saved query-wise comparison history ordered newest first."""
    rows = _service(db, hybrid_search).list_history(limit=limit, offset=offset)
    return [LiveComparisonHistoryItemResponse.model_validate(r) for r in rows]


@router.get("/{comparison_id}", response_model=LiveComparisonDetailResponse)
def get_live_search_comparison(
    comparison_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> LiveComparisonDetailResponse:
    """Load a saved query-wise comparison snapshot with labels and computed metrics."""
    res = _service(db, hybrid_search).get_comparison(comparison_id)
    return LiveComparisonDetailResponse.model_validate(res)


@router.delete("/{comparison_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_live_search_comparison(
    comparison_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> None:
    """Delete a saved query-wise comparison record and its relevance labels."""
    _service(db, hybrid_search).delete_comparison(comparison_id)


@router.put("/{comparison_id}/labels", response_model=LiveComparisonDetailResponse)
def upsert_live_comparison_label(
    comparison_id: uuid.UUID,
    payload: LiveComparisonLabelRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> LiveComparisonDetailResponse:
    """Save or update a verified 0..3 relevance label for a chunk in a comparison."""
    res = _service(db, hybrid_search).upsert_label(
        comparison_id=comparison_id,
        chunk_id=payload.chunk_id,
        document_id=payload.document_id,
        relevance_grade=payload.relevance_grade,
        notes=payload.notes,
    )
    return LiveComparisonDetailResponse.model_validate(res)


@router.delete("/{comparison_id}/labels/{chunk_id}", response_model=LiveComparisonDetailResponse)
def delete_live_comparison_label(
    comparison_id: uuid.UUID,
    chunk_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> LiveComparisonDetailResponse:
    """Remove a saved relevance label from a live comparison and recompute metrics."""
    res = _service(db, hybrid_search).delete_label(
        comparison_id=comparison_id,
        chunk_id=chunk_id,
    )
    return LiveComparisonDetailResponse.model_validate(res)
