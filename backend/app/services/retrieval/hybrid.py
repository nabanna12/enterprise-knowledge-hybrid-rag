"""Hybrid retrieval engine: PostgreSQL FTS + pgvector + RRF + cross-encoder reranking."""

import time
from typing import Literal, Protocol

from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.knowledge import Document, DocumentChunk
from app.repositories.chunks import ChunkEmbeddingRepository
from app.services.embeddings.embedder import LocalEmbeddingService, get_embedding_service
from app.services.reranking.reranker import get_reranker_service
from app.services.retrieval.models import RetrievalFilters, RetrievalResponse, RetrievedChunk
from app.services.retrieval.rrf import reciprocal_rank_fusion

SearchMode = Literal["hybrid", "keyword", "semantic"]


class EmbedderProtocol(Protocol):
    def embed_query(self, query: str) -> list[float]: ...


class RerankerProtocol(Protocol):
    def rerank(
        self,
        query: str,
        hits: list[RetrievedChunk],
        *,
        top_k: int = 10,
        batch_size: int = 16,
    ) -> list[RetrievedChunk]: ...


def _to_retrieved_chunk(
    chunk: DocumentChunk,
    doc: Document,
    *,
    keyword_score: float | None = None,
    keyword_rank: int | None = None,
    vector_score: float | None = None,
    vector_rank: int | None = None,
    final_score: float = 0.0,
    matched_by: list[str] | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=doc.id,
        source_id=doc.knowledge_source_id,
        file_name=doc.file_name,
        file_path=doc.file_path,
        file_extension=doc.file_extension,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        token_count=chunk.token_count,
        page_number=chunk.page_number,
        section_heading=chunk.section_heading,
        file_modified_at=doc.file_modified_at,
        keyword_score=keyword_score,
        keyword_rank=keyword_rank,
        vector_score=vector_score,
        vector_rank=vector_rank,
        final_score=final_score,
        matched_by=matched_by or [],
    )


def keyword_search(
    db: Session,
    query: str,
    *,
    top_k: int = 25,
    filters: RetrievalFilters | None = None,
) -> list[RetrievedChunk]:
    """Run PostgreSQL tsvector keyword search with optional metadata filters."""
    f = filters or RetrievalFilters()
    rows = ChunkEmbeddingRepository(db).keyword_fts_search(
        query=query,
        top_k=top_k,
        source_ids=f.source_ids,
        file_extensions=f.file_extensions,
        date_from=f.date_from,
        date_to=f.date_to,
    )
    return [
        _to_retrieved_chunk(
            chunk,
            doc,
            keyword_score=score,
            keyword_rank=idx,
            final_score=score,
            matched_by=["keyword"],
        )
        for idx, (chunk, doc, score) in enumerate(rows, start=1)
    ]


def semantic_search(
    db: Session,
    query: str,
    *,
    top_k: int = 25,
    filters: RetrievalFilters | None = None,
    embedder: EmbedderProtocol | LocalEmbeddingService | None = None,
) -> list[RetrievedChunk]:
    """Run pgvector cosine similarity search with optional metadata filters."""
    f = filters or RetrievalFilters()
    emb = embedder or get_embedding_service()
    query_vector = emb.embed_query(query)
    rows = ChunkEmbeddingRepository(db).vector_similarity_search(
        query_vector=query_vector,
        top_k=top_k,
        source_ids=f.source_ids,
        file_extensions=f.file_extensions,
        date_from=f.date_from,
        date_to=f.date_to,
    )
    return [
        _to_retrieved_chunk(
            chunk,
            doc,
            vector_score=score,
            vector_rank=idx,
            final_score=score,
            matched_by=["semantic"],
        )
        for idx, (chunk, doc, score) in enumerate(rows, start=1)
    ]


def hybrid_search(
    db: Session,
    query: str,
    *,
    mode: SearchMode = "hybrid",
    top_k: int = 10,
    candidate_k: int = 25,
    use_reranker: bool = True,
    rrf_k: int = 60,
    filters: RetrievalFilters | None = None,
    embedder: EmbedderProtocol | None = None,
    reranker: RerankerProtocol | None = None,
) -> RetrievalResponse:
    """Execute keyword, semantic, or RRF + cross-encoder hybrid retrieval."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise AppError("Search query cannot be empty.")

    t0 = time.perf_counter()
    effective_candidate_k = max(top_k, candidate_k)

    if mode == "keyword":
        kw_hits = keyword_search(db, cleaned_query, top_k=top_k, filters=filters)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return RetrievalResponse(
            query=cleaned_query,
            mode=mode,
            reranked=False,
            latency_ms=elapsed_ms,
            retrieval_ms=elapsed_ms,
            rerank_ms=0,
            keyword_candidates=len(kw_hits),
            semantic_candidates=0,
            hits=kw_hits[:top_k],
        )

    if mode == "semantic":
        sem_hits = semantic_search(
            db,
            cleaned_query,
            top_k=top_k,
            filters=filters,
            embedder=embedder,
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return RetrievalResponse(
            query=cleaned_query,
            mode=mode,
            reranked=False,
            latency_ms=elapsed_ms,
            retrieval_ms=elapsed_ms,
            rerank_ms=0,
            keyword_candidates=0,
            semantic_candidates=len(sem_hits),
            hits=sem_hits[:top_k],
        )

    kw_hits = keyword_search(
        db,
        cleaned_query,
        top_k=effective_candidate_k,
        filters=filters,
    )
    sem_hits = semantic_search(
        db,
        cleaned_query,
        top_k=effective_candidate_k,
        filters=filters,
        embedder=embedder,
    )
    fused = reciprocal_rank_fusion(
        keyword_hits=kw_hits,
        semantic_hits=sem_hits,
        k=rrf_k,
    )
    retrieval_ms = int((time.perf_counter() - t0) * 1000)

    reranked_flag = False
    rerank_ms = 0
    final_hits = fused[:top_k]
    if use_reranker and fused:
        t_rerank = time.perf_counter()
        reranker_svc = reranker or get_reranker_service()
        candidates_to_rerank = fused[:effective_candidate_k]
        final_hits = reranker_svc.rerank(
            cleaned_query,
            candidates_to_rerank,
            top_k=top_k,
        )
        rerank_ms = int((time.perf_counter() - t_rerank) * 1000)
        reranked_flag = True

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return RetrievalResponse(
        query=cleaned_query,
        mode=mode,
        reranked=reranked_flag,
        latency_ms=elapsed_ms,
        retrieval_ms=retrieval_ms,
        rerank_ms=rerank_ms,
        keyword_candidates=len(kw_hits),
        semantic_candidates=len(sem_hits),
        hits=final_hits,
    )
