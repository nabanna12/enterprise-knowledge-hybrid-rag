"""Reciprocal Rank Fusion (RRF) for combining ranked retrieval lists."""

import uuid

from app.services.retrieval.models import RetrievedChunk


def reciprocal_rank_fusion(
    *,
    keyword_hits: list[RetrievedChunk],
    semantic_hits: list[RetrievedChunk],
    k: int = 60,
    keyword_weight: float = 1.0,
    semantic_weight: float = 1.0,
) -> list[RetrievedChunk]:
    """Fuse keyword and semantic ranked lists using Reciprocal Rank Fusion.

    Each list contributes `weight / (k + rank)` where `rank` is 1-based.
    Duplicate chunks appearing in both lists accumulate both contributions.
    """
    if k < 1:
        raise ValueError("RRF constant k must be >= 1.")

    fused: dict[uuid.UUID, RetrievedChunk] = {}

    for rank_idx, hit in enumerate(keyword_hits, start=1):
        contrib = keyword_weight / (k + rank_idx)
        entry = RetrievedChunk(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            source_id=hit.source_id,
            file_name=hit.file_name,
            file_path=hit.file_path,
            file_extension=hit.file_extension,
            chunk_index=hit.chunk_index,
            content=hit.content,
            token_count=hit.token_count,
            page_number=hit.page_number,
            section_heading=hit.section_heading,
            file_modified_at=hit.file_modified_at,
            keyword_score=hit.keyword_score,
            keyword_rank=rank_idx,
            rrf_score=contrib,
            final_score=contrib,
            matched_by=["keyword"],
        )
        fused[hit.chunk_id] = entry

    for rank_idx, hit in enumerate(semantic_hits, start=1):
        contrib = semantic_weight / (k + rank_idx)
        existing = fused.get(hit.chunk_id)
        if existing is not None:
            existing.vector_score = hit.vector_score
            existing.vector_rank = rank_idx
            existing.rrf_score += contrib
            existing.final_score = existing.rrf_score
            if "semantic" not in existing.matched_by:
                existing.matched_by.append("semantic")
        else:
            fused[hit.chunk_id] = RetrievedChunk(
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                source_id=hit.source_id,
                file_name=hit.file_name,
                file_path=hit.file_path,
                file_extension=hit.file_extension,
                chunk_index=hit.chunk_index,
                content=hit.content,
                token_count=hit.token_count,
                page_number=hit.page_number,
                section_heading=hit.section_heading,
                file_modified_at=hit.file_modified_at,
                vector_score=hit.vector_score,
                vector_rank=rank_idx,
                rrf_score=contrib,
                final_score=contrib,
                matched_by=["semantic"],
            )

    ranked = list(fused.values())
    ranked.sort(
        key=lambda item: (
            -item.rrf_score,
            -(item.vector_score if item.vector_score is not None else -1.0),
            -(item.keyword_score if item.keyword_score is not None else -1.0),
        )
    )
    return ranked
