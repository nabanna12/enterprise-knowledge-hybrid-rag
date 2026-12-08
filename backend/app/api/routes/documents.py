"""Document browsing, metadata inspection, read-only preview, and removal endpoints."""

import uuid

from fastapi import APIRouter, Query, status

from app.api.dependencies import AppSettings, DbSession, LocalAuthToken
from app.core.exceptions import ResourceNotFoundError
from app.core.security import resolve_authorized_path
from app.repositories.chunks import ChunkEmbeddingRepository
from app.repositories.knowledge import DocumentRepository, KnowledgeSourceRepository
from app.repositories.operations import AuditLogRepository
from app.schemas.knowledge import (
    DocumentChunkResponse,
    DocumentListResponse,
    DocumentPagePreview,
    DocumentPreviewResponse,
    DocumentReindexResponse,
    DocumentResponse,
)
from app.services.extraction.extractors import extract_document
from app.services.orchestration.ingestion import reindex_single_document

router = APIRouter(prefix="/documents", tags=["Documents"])


@router.get("", response_model=DocumentListResponse)
def list_documents(
    db: DbSession,
    _: LocalAuthToken,
    source_id: uuid.UUID | None = None,
    extension: str | None = None,
    extraction_status: str | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DocumentListResponse:
    """Browse and filter indexed documents."""
    repo = DocumentRepository(db)
    total, items = repo.list_documents(
        source_id=source_id,
        extension=extension,
        extraction_status=extraction_status,
        query=q,
        limit=limit,
        offset=offset,
    )
    return DocumentListResponse(
        total=total,
        items=[DocumentResponse.model_validate(item) for item in items],
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> DocumentResponse:
    """Get metadata and extraction status for a single indexed document."""
    doc = DocumentRepository(db).get_by_id(document_id)
    if doc is None:
        raise ResourceNotFoundError(f"Document '{document_id}' was not found.")
    return DocumentResponse.model_validate(doc)


@router.get("/{document_id}/preview", response_model=DocumentPreviewResponse)
def preview_document(
    document_id: uuid.UUID,
    db: DbSession,
    settings: AppSettings,
    _: LocalAuthToken,
    max_pages: int = Query(default=10, ge=1, le=50),
) -> DocumentPreviewResponse:
    """Read-only preview of an authorized document's extracted pages."""
    doc = DocumentRepository(db).get_by_id(document_id)
    if doc is None:
        raise ResourceNotFoundError(f"Document '{document_id}' was not found.")

    source = KnowledgeSourceRepository(db).get_by_id(doc.knowledge_source_id)
    if source is None:
        raise ResourceNotFoundError("Parent knowledge source for document was not found.")

    resolved_path = resolve_authorized_path(doc.file_path, [source.folder_path])
    extraction = extract_document(
        resolved_path,
        max_file_size_mb=settings.MAX_FILE_SIZE_MB,
        tesseract_cmd=settings.TESSERACT_CMD,
    )

    pages = [
        DocumentPagePreview(
            page_number=p.page_number,
            text=p.text,
            headings=p.headings,
            tables=p.tables,
            ocr_used=p.ocr_used,
        )
        for p in extraction.pages[:max_pages]
    ]

    return DocumentPreviewResponse(
        document_id=doc.id,
        file_name=doc.file_name,
        file_path=doc.file_path,
        file_extension=doc.file_extension,
        extraction_status=extraction.status,
        page_count=extraction.page_count,
        title=extraction.title or doc.title,
        author=extraction.author or doc.author,
        ocr_used=extraction.ocr_used,
        warnings=extraction.warnings,
        pages=pages,
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> None:
    """Remove a document from the searchable index without deleting the file on disk."""
    repo = DocumentRepository(db)
    doc = repo.get_by_id(document_id)
    if doc is None:
        raise ResourceNotFoundError(f"Document '{document_id}' was not found.")

    file_path = doc.file_path
    repo.delete(doc)
    AuditLogRepository(db).record(
        action="document.deleted_from_index",
        resource_type="document",
        resource_id=str(document_id),
        details={"file_path": file_path},
    )


@router.get("/{document_id}/chunks", response_model=list[DocumentChunkResponse])
def list_document_chunks(
    document_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> list[DocumentChunkResponse]:
    """List chunks and pgvector embedding metadata for an indexed document."""
    doc = DocumentRepository(db).get_by_id(document_id)
    if doc is None:
        raise ResourceNotFoundError(f"Document '{document_id}' was not found.")

    chunks = ChunkEmbeddingRepository(db).list_chunks_for_document(document_id)
    return [
        DocumentChunkResponse(
            id=c.id,
            document_id=c.document_id,
            chunk_index=c.chunk_index,
            content=c.content,
            token_count=c.token_count,
            page_number=c.page_number,
            section_heading=c.section_heading,
            chunk_metadata=c.chunk_metadata,
            has_embedding=c.embedding is not None,
            embedding_model=c.embedding.model_name if c.embedding else None,
            embedding_dimension=c.embedding.dimension if c.embedding else None,
            created_at=c.created_at,
        )
        for c in chunks
    ]


@router.post("/{document_id}/reindex", response_model=DocumentReindexResponse)
def reindex_document(
    document_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> DocumentReindexResponse:
    """Re-extract, re-chunk, and re-embed a single document, replacing stale vectors."""
    doc = DocumentRepository(db).get_by_id(document_id)
    if doc is None:
        raise ResourceNotFoundError(f"Document '{document_id}' was not found.")
    result = reindex_single_document(db, document_id)
    return DocumentReindexResponse(**result)
