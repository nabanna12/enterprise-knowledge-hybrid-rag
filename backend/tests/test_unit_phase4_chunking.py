"""Unit tests for Phase 4 text cleaning, token-aware chunking, and vector validation."""

import pytest

from app.services.chunking.chunker import chunk_pages, count_tokens
from app.services.embeddings.embedder import EmbeddingDimensionError, LocalEmbeddingService
from app.services.extraction.models import ExtractedPage
from app.services.preprocessing.cleaner import clean_extracted_pages, clean_text


def test_clean_text_normalizes_whitespace_hyphenation_and_controls() -> None:
    raw = "Enterprise\x00  Know-\nledge\t\tAI\r\n\r\n\r\n\r\nLine   two."
    cleaned = clean_text(raw)
    assert "\x00" not in cleaned
    assert "Knowledge AI" in cleaned
    assert "\n\n\n" not in cleaned
    assert "Line two." in cleaned


def test_clean_extracted_pages_preserves_metadata() -> None:
    pages = [ExtractedPage(page_number=2, text="  Hello   world  ", headings=["  Intro  "], ocr_used=True)]
    cleaned = clean_extracted_pages(pages)
    assert len(cleaned) == 1
    assert cleaned[0].page_number == 2
    assert cleaned[0].text == "Hello world"
    assert cleaned[0].headings == ["Intro"]
    assert cleaned[0].ocr_used is True


def test_chunk_pages_respects_token_limits_overlap_and_references() -> None:
    para = " ".join(["Enterprise knowledge retrieval combines dense embeddings and keyword search."] * 18)
    pages = [
        ExtractedPage(page_number=1, text=f"Section A\n\n{para}", headings=["Section A"]),
        ExtractedPage(page_number=2, text=f"Section B\n\n{para}", headings=["Section B"]),
    ]

    chunks = chunk_pages(pages, chunk_size_tokens=160, chunk_overlap_tokens=30)
    assert len(chunks) >= 3
    for idx, ch in enumerate(chunks):
        assert ch.chunk_index == idx
        assert 0 < ch.token_count <= 160
        assert ch.page_number in (1, 2)
        assert ch.section_heading in ("Section A", "Section B")


def test_chunk_pages_invalid_config_raises() -> None:
    pages = [ExtractedPage(page_number=1, text="hello")]
    with pytest.raises(ValueError):
        chunk_pages(pages, chunk_size_tokens=20, chunk_overlap_tokens=5)
    with pytest.raises(ValueError):
        chunk_pages(pages, chunk_size_tokens=100, chunk_overlap_tokens=100)


def test_embedding_dimension_validator_rejects_mismatch() -> None:
    svc = LocalEmbeddingService(model_name="BAAI/bge-small-en-v1.5", expected_dimension=384, device="cpu")
    valid = svc.validate_vector([0.1] * 384)
    assert len(valid) == 384

    with pytest.raises(EmbeddingDimensionError):
        svc.validate_vector([0.1] * 768)
