"""Pydantic schemas for keyword, semantic, and hybrid search endpoints."""

from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, Field


class SearchFiltersSchema(BaseModel):
    """Optional folder, file extension, and date-range filters for search."""

    source_ids: list[uuid.UUID] | None = None
    file_extensions: list[str] | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None


class SearchRequest(BaseModel):
    """Request payload for hybrid, keyword, or semantic search."""

    query: str = Field(..., min_length=1, max_length=2000)
    mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    top_k: int = Field(default=10, ge=1, le=50)
    candidate_k: int = Field(default=25, ge=5, le=100)
    use_reranker: bool = True
    filters: SearchFiltersSchema = Field(default_factory=SearchFiltersSchema)


class SearchResultItem(BaseModel):
    """Single ranked document chunk returned from search."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID
    file_name: str
    file_path: str
    file_extension: str
    chunk_index: int
    page_number: int | None
    section_heading: str | None
    content: str
    excerpt: str
    file_modified_at: datetime | None
    keyword_score: float | None = None
    keyword_rank: int | None = None
    vector_score: float | None = None
    vector_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    final_score: float
    matched_by: list[str]


class SearchResponse(BaseModel):
    """Search response containing ranked chunks and retrieval diagnostics."""

    query: str
    mode: Literal["hybrid", "keyword", "semantic"]
    reranked: bool
    total_results: int
    latency_ms: int
    keyword_candidates: int
    semantic_candidates: int
    results: list[SearchResultItem]
