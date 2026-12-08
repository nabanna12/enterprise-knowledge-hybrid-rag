"""Repositories for KnowledgeSource and Document persistence."""

from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.knowledge import Document, KnowledgeSource


class KnowledgeSourceRepository:
    """CRUD helpers for authorized KnowledgeSource folders."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def list_all(self) -> list[KnowledgeSource]:
        return list(
            self.db.execute(
                select(KnowledgeSource).order_by(KnowledgeSource.created_at.desc())
            ).scalars().all()
        )

    def get_by_id(self, source_id: uuid.UUID) -> KnowledgeSource | None:
        return self.db.execute(
            select(KnowledgeSource).where(KnowledgeSource.id == source_id)
        ).scalar_one_or_none()

    def get_by_folder_path(self, folder_path: str) -> KnowledgeSource | None:
        return self.db.execute(
            select(KnowledgeSource).where(KnowledgeSource.folder_path == folder_path)
        ).scalar_one_or_none()

    def count_documents(self, source_id: uuid.UUID) -> int:
        count = self.db.execute(
            select(func.count(Document.id)).where(Document.knowledge_source_id == source_id)
        ).scalar_one()
        return int(count or 0)

    def create(
        self,
        *,
        organization_id: uuid.UUID,
        name: str,
        folder_path: str,
        auto_sync: bool = True,
    ) -> KnowledgeSource:
        source = KnowledgeSource(
            organization_id=organization_id,
            name=name,
            folder_path=folder_path,
            auto_sync=auto_sync,
            is_enabled=True,
            is_paused=False,
            status="idle",
        )
        self.db.add(source)
        self.db.commit()
        self.db.refresh(source)
        return source

    def update(self, source: KnowledgeSource, **fields: Any) -> KnowledgeSource:
        for key, value in fields.items():
            if value is not None and hasattr(source, key):
                setattr(source, key, value)
        self.db.commit()
        self.db.refresh(source)
        return source

    def delete(self, source: KnowledgeSource) -> None:
        self.db.delete(source)
        self.db.commit()


class DocumentRepository:
    """Query and upsert helpers for Document records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, document_id: uuid.UUID) -> Document | None:
        return self.db.execute(
            select(Document).where(Document.id == document_id)
        ).scalar_one_or_none()

    def get_by_source_and_path(
        self,
        source_id: uuid.UUID,
        file_path: str,
    ) -> Document | None:
        return self.db.execute(
            select(Document).where(
                Document.knowledge_source_id == source_id,
                Document.file_path == file_path,
            )
        ).scalar_one_or_none()

    def list_by_source(self, source_id: uuid.UUID) -> list[Document]:
        return list(
            self.db.execute(
                select(Document).where(Document.knowledge_source_id == source_id)
            ).scalars().all()
        )

    def list_documents(
        self,
        *,
        source_id: uuid.UUID | None = None,
        extension: str | None = None,
        extraction_status: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[Document]]:
        stmt = select(Document)
        count_stmt = select(func.count(Document.id))

        if source_id is not None:
            stmt = stmt.where(Document.knowledge_source_id == source_id)
            count_stmt = count_stmt.where(Document.knowledge_source_id == source_id)
        if extension:
            ext = extension if extension.startswith(".") else f".{extension}"
            stmt = stmt.where(Document.file_extension == ext.lower())
            count_stmt = count_stmt.where(Document.file_extension == ext.lower())
        if extraction_status:
            stmt = stmt.where(Document.extraction_status == extraction_status)
            count_stmt = count_stmt.where(Document.extraction_status == extraction_status)
        if query:
            pattern = f"%{query}%"
            stmt = stmt.where(Document.file_name.ilike(pattern))
            count_stmt = count_stmt.where(Document.file_name.ilike(pattern))

        total = int(self.db.execute(count_stmt).scalar_one() or 0)
        items = list(
            self.db.execute(
                stmt.order_by(Document.updated_at.desc()).limit(limit).offset(offset)
            ).scalars().all()
        )
        return total, items

    def upsert_document(
        self,
        *,
        source_id: uuid.UUID,
        file_name: str,
        file_path: str,
        file_extension: str,
        mime_type: str | None,
        file_size_bytes: int,
        file_hash: str,
        file_modified_at: datetime | None,
        page_count: int | None,
        title: str | None,
        author: str | None,
        doc_metadata: dict[str, Any],
        extraction_status: str,
        error_message: str | None,
    ) -> Document:
        doc = self.get_by_source_and_path(source_id, file_path)
        now = datetime.now(timezone.utc)
        if doc is None:
            doc = Document(
                knowledge_source_id=source_id,
                file_name=file_name,
                file_path=file_path,
                file_extension=file_extension,
                mime_type=mime_type,
                file_size_bytes=file_size_bytes,
                file_hash=file_hash,
                file_modified_at=file_modified_at,
                page_count=page_count,
                title=title,
                author=author,
                doc_metadata=doc_metadata,
                extraction_status=extraction_status,
                error_message=error_message,
                indexed_at=now,
            )
            self.db.add(doc)
        else:
            doc.file_name = file_name
            doc.file_extension = file_extension
            doc.mime_type = mime_type
            doc.file_size_bytes = file_size_bytes
            doc.file_hash = file_hash
            doc.file_modified_at = file_modified_at
            doc.page_count = page_count
            doc.title = title
            doc.author = author
            doc.doc_metadata = doc_metadata
            doc.extraction_status = extraction_status
            doc.error_message = error_message
            doc.indexed_at = now

        self.db.commit()
        self.db.refresh(doc)
        return doc

    def delete(self, doc: Document) -> None:
        self.db.delete(doc)
        self.db.commit()
