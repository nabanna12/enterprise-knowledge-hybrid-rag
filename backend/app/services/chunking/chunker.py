"""Token-aware chunking with section heading and page reference preservation."""

from dataclasses import dataclass, field
from functools import lru_cache
import re
from typing import Any

import tiktoken

from app.services.extraction.models import ExtractedPage

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(slots=True)
class TextChunk:
    """Single chunk ready for storage in document_chunks and embedding."""

    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_heading: str | None
    metadata: dict[str, Any] = field(default_factory=dict)


@lru_cache(maxsize=1)
def _get_encoder() -> tiktoken.Encoding | None:
    try:
        return tiktoken.get_encoding("cl100k_base")
    except Exception:
        return None


def count_tokens(text: str) -> int:
    """Count tokens using cl100k_base (with deterministic word fallback if offline)."""
    if not text:
        return 0
    enc = _get_encoder()
    if enc is not None:
        return len(enc.encode(text))
    return max(1, int(len(text.split()) * 1.3))


def _split_long_segment(
    text: str,
    max_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    """Split an oversized paragraph by sentences or exact token window."""
    if count_tokens(text) <= max_tokens:
        return [text]

    enc = _get_encoder()
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    if len(sentences) > 1:
        pieces: list[str] = []
        current: list[str] = []
        for sent in sentences:
            if count_tokens(sent) > max_tokens:
                if current:
                    pieces.append(" ".join(current))
                    current = []
                pieces.extend(_split_by_token_window(sent, max_tokens, overlap_tokens, enc))
                continue

            candidate = " ".join(current + [sent]) if current else sent
            if current and count_tokens(candidate) > max_tokens:
                pieces.append(" ".join(current))
                overlap_buf: list[str] = []
                for prev in reversed(current):
                    test_overlap = " ".join([prev] + overlap_buf)
                    if count_tokens(test_overlap) <= overlap_tokens and count_tokens(
                        f"{test_overlap} {sent}"
                    ) <= max_tokens:
                        overlap_buf.insert(0, prev)
                    else:
                        break
                current = overlap_buf + [sent]
            else:
                current.append(sent)
        if current:
            pieces.append(" ".join(current))
        return pieces

    return _split_by_token_window(text, max_tokens, overlap_tokens, enc)


def _split_by_token_window(
    text: str,
    max_tokens: int,
    overlap_tokens: int,
    enc: tiktoken.Encoding | None,
) -> list[str]:
    if enc is not None:
        tokens = enc.encode(text)
        step = max(1, max_tokens - overlap_tokens)
        out: list[str] = []
        for start in range(0, len(tokens), step):
            window = tokens[start : start + max_tokens]
            decoded = enc.decode(window).strip()
            if decoded:
                out.append(decoded)
            if start + max_tokens >= len(tokens):
                break
        return out

    words = text.split()
    word_limit = max(10, int(max_tokens / 1.35))
    word_overlap = max(0, int(overlap_tokens / 1.35))
    step = max(1, word_limit - word_overlap)
    return [" ".join(words[i : i + word_limit]) for i in range(0, len(words), step)]


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    chunk_size_tokens: int = 600,
    chunk_overlap_tokens: int = 90,
) -> list[TextChunk]:
    """Chunk extracted pages into token-bounded segments preserving page & section context."""
    if chunk_size_tokens < 50:
        raise ValueError("chunk_size_tokens must be at least 50.")
    if chunk_overlap_tokens < 0 or chunk_overlap_tokens >= chunk_size_tokens:
        raise ValueError("chunk_overlap_tokens must be >= 0 and < chunk_size_tokens.")

    blocks: list[tuple[int, str | None, str, bool]] = []
    active_heading: str | None = None

    for page in pages:
        if not page.text or not page.text.strip():
            continue
        if page.headings:
            active_heading = page.headings[0]

        page_heading_set = set(page.headings)
        raw_paragraphs = [p.strip() for p in page.text.split("\n\n") if p.strip()]
        for para in raw_paragraphs:
            if para in page_heading_set:
                active_heading = para
            is_table = para.startswith("[Table]")
            for sub in _split_long_segment(para, chunk_size_tokens, chunk_overlap_tokens):
                blocks.append((page.page_number, active_heading, sub, is_table))

    if not blocks:
        return []

    chunks: list[TextChunk] = []
    current_blocks: list[tuple[int, str | None, str, bool]] = []

    def _joined_text(selected: list[tuple[int, str | None, str, bool]]) -> str:
        return "\n\n".join(b[2] for b in selected).strip()

    def _emit_chunk(selected: list[tuple[int, str | None, str, bool]]) -> None:
        text = _joined_text(selected)
        if not text:
            return
        pages_covered = sorted({b[0] for b in selected})
        first_page = selected[0][0]
        heading = next((b[1] for b in selected if b[1]), None)
        has_table = any(b[3] for b in selected)
        chunks.append(
            TextChunk(
                chunk_index=len(chunks),
                content=text,
                token_count=count_tokens(text),
                page_number=first_page,
                section_heading=heading,
                metadata={
                    "source_pages": pages_covered,
                    "has_table": has_table,
                },
            )
        )

    for block in blocks:
        candidate_blocks = current_blocks + [block]
        if current_blocks and count_tokens(_joined_text(candidate_blocks)) > chunk_size_tokens:
            _emit_chunk(current_blocks)

            overlap_blocks: list[tuple[int, str | None, str, bool]] = []
            if chunk_overlap_tokens > 0:
                for prev in reversed(current_blocks):
                    test_overlap = [prev] + overlap_blocks
                    if (
                        count_tokens(_joined_text(test_overlap)) <= chunk_overlap_tokens
                        and count_tokens(_joined_text(test_overlap + [block])) <= chunk_size_tokens
                    ):
                        overlap_blocks.insert(0, prev)
                    else:
                        break

            current_blocks = overlap_blocks + [block]
        else:
            current_blocks = candidate_blocks

    if current_blocks:
        _emit_chunk(current_blocks)

    return chunks
