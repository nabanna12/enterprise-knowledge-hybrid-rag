"""Insufficient-evidence detection and refusal logic for grounded RAG."""

from dataclasses import dataclass

from app.services.retrieval.models import RetrievalResponse, RetrievedChunk

INSUFFICIENT_EVIDENCE_RESPONSE = (
    "I found insufficient supporting evidence in your authorized knowledge base "
    "to answer this question reliably. Try rephrasing your query, broadening your source "
    "filters, or indexing additional relevant documents."
)


@dataclass(slots=True)
class EvidenceThresholds:
    """Calibrated thresholds for BGE-small-en-v1.5 cosine and MS-MARCO MiniLM reranker."""

    min_vector_score: float = 0.50
    min_rerank_score: float = -2.0
    keyword_veto_rerank_score: float = -6.0
    keyword_veto_vector_score: float = 0.45


@dataclass(slots=True)
class EvidenceAssessment:
    """Result of evaluating whether retrieved chunks support a grounded answer."""

    sufficient: bool
    reason: str
    supporting_hits: list[RetrievedChunk]


def _is_hit_sufficient(hit: RetrievedChunk, cfg: EvidenceThresholds) -> bool:
    if hit.rerank_score is not None and hit.rerank_score >= cfg.min_rerank_score:
        return True
    if hit.vector_score is not None and hit.vector_score >= cfg.min_vector_score:
        return True
    if hit.keyword_score is not None and hit.keyword_score > 0.0:
        weak_rerank = hit.rerank_score is not None and hit.rerank_score < cfg.keyword_veto_rerank_score
        weak_vector = hit.vector_score is None or hit.vector_score < cfg.keyword_veto_vector_score
        if not (weak_rerank and weak_vector):
            return True
    return False


def assess_evidence_sufficiency(
    retrieval: RetrievalResponse,
    thresholds: EvidenceThresholds | None = None,
) -> EvidenceAssessment:
    """Determine if retrieved evidence is strong enough to answer without hallucination."""
    cfg = thresholds or EvidenceThresholds()
    if not retrieval.hits:
        return EvidenceAssessment(
            sufficient=False,
            reason="no_matching_documents",
            supporting_hits=[],
        )

    supporting = [hit for hit in retrieval.hits if _is_hit_sufficient(hit, cfg)]
    if not supporting:
        return EvidenceAssessment(
            sufficient=False,
            reason="low_relevance_evidence",
            supporting_hits=[],
        )

    return EvidenceAssessment(
        sufficient=True,
        reason="sufficient_evidence",
        supporting_hits=supporting,
    )
