"""Local CPU embedding service with batch generation and dimension validation."""

import logging
import threading
from typing import Sequence

from sentence_transformers import SentenceTransformer

from app.config import get_settings

logger = logging.getLogger(__name__)


class EmbeddingDimensionError(ValueError):
    """Raised when generated vectors do not match configured pgvector column dimension."""


class LocalEmbeddingService:
    """Thread-safe lazy loader and batch encoder for local SentenceTransformer models."""

    def __init__(
        self,
        model_name: str | None = None,
        expected_dimension: int | None = None,
        device: str | None = None,
    ) -> None:
        settings = get_settings()
        self.model_name = model_name or settings.EMBEDDING_MODEL_NAME
        self.expected_dimension = expected_dimension or settings.EMBEDDING_DIMENSION
        self.device = device or settings.EMBEDDING_DEVICE
        self.model_version = "1.0"
        self._model: SentenceTransformer | None = None
        self._lock = threading.Lock()

    def _load_model(self) -> SentenceTransformer:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                logger.info(
                    "Loading local embedding model '%s' on device='%s'",
                    self.model_name,
                    self.device,
                )
                model = SentenceTransformer(self.model_name, device=self.device)
                actual_dim = model.get_sentence_embedding_dimension()
                if actual_dim != self.expected_dimension:
                    raise EmbeddingDimensionError(
                        f"Embedding model '{self.model_name}' outputs {actual_dim} dimensions, "
                        f"expected {self.expected_dimension}."
                    )
                self._model = model
        return self._model

    def validate_vector(self, vector: Sequence[float]) -> list[float]:
        """Validate vector length and convert elements to plain Python floats."""
        if len(vector) != self.expected_dimension:
            raise EmbeddingDimensionError(
                f"Vector dimension mismatch: got {len(vector)}, expected {self.expected_dimension}."
            )
        return [float(x) for x in vector]

    def embed_texts(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        """Generate normalized dense vectors for a batch of document chunk texts."""
        if not texts:
            return []
        model = self._load_model()
        raw_vectors = model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [self.validate_vector(vec.tolist()) for vec in raw_vectors]

    def embed_query(self, query: str) -> list[float]:
        """Generate a normalized dense vector for a search query using the same model."""
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Query text cannot be empty.")
        # BGE models perform best on asymmetric retrieval when queries carry the BGE prefix.
        prefixed = (
            f"Represent this sentence for searching relevant passages: {cleaned}"
            if "bge" in self.model_name.lower()
            else cleaned
        )
        return self.embed_texts([prefixed], batch_size=1)[0]


_SERVICE_LOCK = threading.Lock()
_DEFAULT_SERVICE: LocalEmbeddingService | None = None


def get_embedding_service() -> LocalEmbeddingService:
    """Return process-wide cached LocalEmbeddingService singleton."""
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        with _SERVICE_LOCK:
            if _DEFAULT_SERVICE is None:
                _DEFAULT_SERVICE = LocalEmbeddingService()
    return _DEFAULT_SERVICE
