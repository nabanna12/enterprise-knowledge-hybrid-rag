"""Local CPU cross-encoder reranking service for high-precision passage ordering."""

import logging
import threading

from sentence_transformers import CrossEncoder

from app.config import get_settings
from app.services.retrieval.models import RetrievedChunk

logger = logging.getLogger(__name__)


class CrossEncoderRerankerService:
    """Thread-safe lazy loader and scorer for CrossEncoder reranking models."""

    def __init__(
        self,
        model_name: str | None = None,
        device: str | None = None,
    ) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.RERANKER_MODEL_NAME
        self.device = device or settings.RERANKER_DEVICE
        self._model: CrossEncoder | None = None
        self._lock = threading.Lock()

    def _load_model(self) -> CrossEncoder:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                logger.info(
                    "Loading cross-encoder reranker '%s' on device='%s'",
                    self.model_name,
                    self.device,
                )
                self._model = CrossEncoder(self.model_name, device=self.device)
        return self._model

    def score_pairs(
        self,
        query: str,
        passages: list[str],
        *,
        batch_size: int = 16,
    ) -> list[float]:
        """Compute relevance logit scores for `(query, passage)` pairs."""
        if not passages:
            return []
        cleaned_query = query.strip()
        if not cleaned_query:
            raise ValueError("Query text cannot be empty for reranking.")

        model = self._load_model()
        pairs = [(cleaned_query, text) for text in passages]
        raw_scores = model.predict(
            pairs,
            batch_size=batch_size,
            show_progress_bar=False,
        )
        return [float(s) for s in raw_scores]

    def rerank(
        self,
        query: str,
        hits: list[RetrievedChunk],
        *,
        top_k: int = 10,
        batch_size: int = 16,
    ) -> list[RetrievedChunk]:
        """Score retrieved chunks with the cross-encoder and return top_k sorted hits."""
        if not hits:
            return []

        scores = self.score_pairs(
            query,
            [hit.content for hit in hits],
            batch_size=batch_size,
        )
        for hit, score in zip(hits, scores, strict=True):
            hit.rerank_score = score
            hit.final_score = score

        reranked = sorted(
            hits,
            key=lambda item: (
                -(item.rerank_score if item.rerank_score is not None else -1e9),
                -item.rrf_score,
            ),
        )
        return reranked[:top_k]


_RERANKER_LOCK = threading.Lock()
_DEFAULT_RERANKER: CrossEncoderRerankerService | None = None


def get_reranker_service() -> CrossEncoderRerankerService:
    """Return process-wide cached CrossEncoderRerankerService singleton."""
    global _DEFAULT_RERANKER
    if _DEFAULT_RERANKER is None:
        with _RERANKER_LOCK:
            if _DEFAULT_RERANKER is None:
                _DEFAULT_RERANKER = CrossEncoderRerankerService()
    return _DEFAULT_RERANKER
