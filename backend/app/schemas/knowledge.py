"""Pydantic schemas for knowledge sources, documents, and preview responses."""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, Field


class KnowledgeSourceCreate(BaseModel):
    """Request to authorize a local folder as a knowledge source."""

    folder_path: str = Field(..., min_length=1, max_length=1024)
    name: str | None = Field(default=None, max_length=255)
    auto_sync: bool = True


class KnowledgeSourceUpdate(BaseModel):
    """Request to update knowledge source settings or pause/resume indexing."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_enabled: bool | None = None
    is_paused: bool | None = None
    auto_sync: bool | None = None


class KnowledgeSourceResponse(BaseModel):
    """Serialized authorized knowledge source."""

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    folder_path: str
    is_enabled: bool
    is_paused: bool
    auto_sync: bool
    status: str
    document_count: int = 0
    last_indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ScanTriggerRequest(BaseModel):
    """Options for triggering folder scan, extraction, chunking, and embedding."""

    run_async: bool = True
    wait_seconds: float = Field(default=0.0, ge=0.0, le=120.0)
    force_reindex: bool = False


class DocumentResponse(BaseModel):
    """Serialized indexed document record."""

    id: uuid.UUID
    knowledge_source_id: uuid.UUID
    file_name: str
    file_path: str
    file_extension: str
    mime_type: str | None
    file_size_bytes: int
    file_hash: str
    page_count: int | None
    title: str | None
    author: str | None
    doc_metadata: dict[str, Any]
    extraction_status: str
    error_message: str | None
    file_modified_at: datetime | None
    indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class DocumentListResponse(BaseModel):
    """Paginated list of indexed documents."""

    total: int
    items: list[DocumentResponse]


class DocumentPagePreview(BaseModel):
    """Single extracted page/sheet/slide for preview."""

    page_number: int
    text: str
    headings: list[str]
    tables: list[str]
    ocr_used: bool


class DocumentPreviewResponse(BaseModel):
    """Read-only extracted document preview response."""

    document_id: uuid.UUID
    file_name: str
    file_path: str
    file_extension: str
    extraction_status: str
    page_count: int
    title: str | None
    author: str | None
    ocr_used: bool
    warnings: list[str]
    pages: list[DocumentPagePreview]


class DocumentChunkResponse(BaseModel):
    """Serialized document chunk with embedding status metadata."""

    id: uuid.UUID
    document_id: uuid.UUID
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_heading: str | None
    chunk_metadata: dict[str, Any]
    has_embedding: bool
    embedding_model: str | None = None
    embedding_dimension: int | None = None
    created_at: datetime


class DocumentReindexResponse(BaseModel):
    """Result summary for single-document re-indexing."""

    document_id: str
    extraction_status: str
    chunks_created: int
    embedding_model: str
