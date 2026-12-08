"""Data structures for document extraction results."""

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(slots=True)
class ExtractedPage:
    """Extracted content for a single document page, slide, or worksheet."""

    page_number: int
    text: str
    headings: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    ocr_used: bool = False


@dataclass(slots=True)
class ExtractionResult:
    """Structured extraction output returned by all document extractors."""

    status: Literal["completed", "empty", "failed"]
    pages: list[ExtractedPage] = field(default_factory=list)
    full_text: str = ""
    headings: list[str] = field(default_factory=list)
    tables_count: int = 0
    page_count: int = 0
    title: str | None = None
    author: str | None = None
    ocr_used: bool = False
    ocr_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error_message: str | None = None
    extra_metadata: dict[str, Any] = field(default_factory=dict)

    def to_metadata_dict(self, preview_limit: int = 2000) -> dict[str, Any]:
        """Build a compact JSON-serializable metadata summary for PostgreSQL storage."""
        return {
            "headings": self.headings[:50],
            "tables_count": self.tables_count,
            "ocr_used": self.ocr_used,
            "ocr_pages": self.ocr_pages,
            "warnings": self.warnings,
            "extracted_char_count": len(self.full_text),
            "preview_excerpt": self.full_text[:preview_limit],
            **self.extra_metadata,
        }
