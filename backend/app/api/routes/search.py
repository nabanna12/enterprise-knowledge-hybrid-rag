"""Authenticated keyword, semantic, and hybrid RRF + reranked search endpoints."""

from typing import Literal
import uuid

from fastapi import APIRouter, Query

from app.api.dependencies import DbSession, LocalAuthToken
from app.repositories.operations import AuditLogRepository
from app.schemas.search import SearchRequest, SearchResponse, SearchResultItem
from app.services.retrieval.hybrid import hybrid_search
from app.services.retrieval.models import RetrievalFilters

router = APIRouter(prefix="/search", tags=["Search"])


def _execute_search(db: DbSession, payload: SearchRequest) -> SearchResponse:
    filters = RetrievalFilters(
        source_ids=payload.filters.source_ids,
        file_extensions=payload.filters.file_extensions,
        date_from=payload.filters.date_from,
        date_to=payload.filters.date_to,
    )
    result = hybrid_search(
        db,
        payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        use_reranker=payload.use_reranker,
        filters=filters,
    )

    AuditLogRepository(db).record(
        action="search.executed",
        resource_type="search",
        details={
            "mode": result.mode,
            "reranked": result.reranked,
            "total_results": len(result.hits),
            "latency_ms": result.latency_ms,
        },
    )

    return SearchResponse(
        query=result.query,
        mode=payload.mode,
        reranked=result.reranked,
        total_results=len(result.hits),
        latency_ms=result.latency_ms,
        keyword_candidates=result.keyword_candidates,
        semantic_candidates=result.semantic_candidates,
        results=[
            SearchResultItem(
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                source_id=hit.source_id,
                file_name=hit.file_name,
                file_path=hit.file_path,
                file_extension=hit.file_extension,
                chunk_index=hit.chunk_index,
                page_number=hit.page_number,
                section_heading=hit.section_heading,
                content=hit.content,
                excerpt=hit.excerpt(),
                file_modified_at=hit.file_modified_at,
                keyword_score=hit.keyword_score,
                keyword_rank=hit.keyword_rank,
                vector_score=hit.vector_score,
                vector_rank=hit.vector_rank,
                rrf_score=hit.rrf_score,
                rerank_score=hit.rerank_score,
                final_score=hit.final_score,
                matched_by=hit.matched_by,
            )
            for hit in result.hits
        ],
    )


@router.post("", response_model=SearchResponse)
def search_knowledge_post(
    payload: SearchRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> SearchResponse:
    """Search indexed document chunks using hybrid, keyword, or semantic retrieval."""
    return _execute_search(db, payload)


@router.get("", response_model=SearchResponse)
def search_knowledge_get(
    db: DbSession,
    _: LocalAuthToken,
    q: str = Query(..., min_length=1, max_length=2000),
    mode: Literal["hybrid", "keyword", "semantic"] = "hybrid",
    top_k: int = Query(default=10, ge=1, le=50),
    use_reranker: bool = True,
    source_id: uuid.UUID | None = None,
    extension: str | None = None,
) -> SearchResponse:
    """Query-parameter search endpoint for quick lookups."""
    payload = SearchRequest(
        query=q,
        mode=mode,
        top_k=top_k,
        use_reranker=use_reranker,
    )
    if source_id is not None:
        payload.filters.source_ids = [source_id]
    if extension:
        payload.filters.file_extensions = [extension]
    return _execute_search(db, payload)
