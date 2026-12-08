"""Text cleaning and normalization utilities for extracted document content."""

import re
import unicodedata

from app.services.extraction.models import ExtractedPage

_HYPHEN_BREAK_RE = re.compile(r"([a-z])-\n([a-z])")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"[ \t\u00a0]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def clean_text(text: str) -> str:
    """Normalize unicode, strip control chars, repair hyphenated breaks, and tidy whitespace."""
    if not text:
        return ""

    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _CONTROL_CHARS_RE.sub("", normalized)
    normalized = _HYPHEN_BREAK_RE.sub(r"\1\2", normalized)

    cleaned_lines: list[str] = []
    for line in normalized.split("\n"):
        collapsed = _MULTI_SPACE_RE.sub(" ", line).strip()
        cleaned_lines.append(collapsed)

    joined = "\n".join(cleaned_lines)
    joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
    return joined.strip()


def clean_extracted_pages(pages: list[ExtractedPage]) -> list[ExtractedPage]:
    """Return normalized copies of extracted pages without mutating inputs."""
    cleaned: list[ExtractedPage] = []
    for page in pages:
        cleaned_text = clean_text(page.text)
        cleaned_headings = [clean_text(h) for h in page.headings if clean_text(h)]
        cleaned_tables = [clean_text(t) for t in page.tables if clean_text(t)]
        cleaned.append(
            ExtractedPage(
                page_number=page.page_number,
                text=cleaned_text,
                headings=cleaned_headings,
                tables=cleaned_tables,
                ocr_used=page.ocr_used,
            )
        )
    return cleaned
