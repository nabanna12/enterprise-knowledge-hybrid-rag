"""Unit tests for Phase 4 local CPU embeddings and tiktoken token counting."""

import math

import pytest

from app.services.chunking.chunker import _get_encoder, count_tokens
from app.services.embeddings.embedder import EmbeddingDimensionError, LocalEmbeddingService


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    return dot / (norm_a * norm_b)


def test_tiktoken_cl100k_base_loaded_and_counting() -> None:
    enc = _get_encoder()
    assert enc is not None
    sample = "Enterprise Knowledge AI uses PostgreSQL pgvector."
    assert count_tokens(sample) == len(enc.encode(sample))
    assert count_tokens("") == 0


def test_local_embedding_service_cpu_vectors_and_similarity() -> None:
    svc = LocalEmbeddingService(
        model_name="BAAI/bge-small-en-v1.5",
        expected_dimension=384,
        device="cpu",
    )
    assert svc.embed_texts([]) == []

    texts = [
        "PostgreSQL pgvector stores dense 384-dimensional embeddings for semantic search.",
        "Annual vacation policy requires manager approval two weeks in advance.",
    ]
    vectors = svc.embed_texts(texts, batch_size=2)
    assert len(vectors) == 2
    for vec in vectors:
        assert len(vec) == 384
        assert all(isinstance(x, float) for x in vec)
        norm = math.sqrt(sum(x * x for x in vec))
        assert norm == pytest.approx(1.0, abs=1e-4)

    query_vec = svc.embed_query("How does pgvector store semantic search embeddings?")
    assert len(query_vec) == 384
    sim_relevant = _cosine_similarity(query_vec, vectors[0])
    sim_unrelated = _cosine_similarity(query_vec, vectors[1])
    assert sim_relevant > sim_unrelated
    assert sim_relevant > 0.4


def test_embed_query_rejects_blank_input() -> None:
    svc = LocalEmbeddingService(
        model_name="BAAI/bge-small-en-v1.5",
        expected_dimension=384,
        device="cpu",
    )
    with pytest.raises(ValueError):
        svc.embed_query("   ")


def test_local_embedding_service_rejects_wrong_expected_dimension() -> None:
    svc = LocalEmbeddingService(
        model_name="BAAI/bge-small-en-v1.5",
        expected_dimension=768,
        device="cpu",
    )
    with pytest.raises(EmbeddingDimensionError):
        svc.embed_texts(["test dimension mismatch"])
