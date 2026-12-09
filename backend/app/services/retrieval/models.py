"""Data structures for keyword, semantic, RRF, and reranked retrieval."""

from dataclasses import dataclass, field
from datetime import datetime
import uuid


@dataclass(slots=True)
class RetrievalFilters:
    """Metadata filters shared across keyword and semantic retrieval."""

    source_ids: list[uuid.UUID] | None = None
    file_extensions: list[str] | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None


@dataclass(slots=True)
class RetrievedChunk:
    """Single retrieved chunk with scores from keyword, vector, RRF, and reranking stages."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID
    file_name: str
    file_path: str
    file_extension: str
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_heading: str | None
    file_modified_at: datetime | None
    keyword_score: float | None = None
    keyword_rank: int | None = None
    vector_score: float | None = None
    vector_rank: int | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    final_score: float = 0.0
    matched_by: list[str] = field(default_factory=list)

    def excerpt(self, max_chars: int = 320) -> str:
        """Return a compact display excerpt without altering stored content."""
        collapsed = " ".join(self.content.split())
        if len(collapsed) <= max_chars:
            return collapsed
        return collapsed[: max_chars - 3].rstrip() + "..."


@dataclass(slots=True)
class RetrievalResponse:
    """Aggregated retrieval output returned by the hybrid search engine."""

    query: str
    mode: str
    reranked: bool
    latency_ms: int
    keyword_candidates: int
    semantic_candidates: int
    hits: list[RetrievedChunk]
    retrieval_ms: int = 0
    rerank_ms: int = 0
