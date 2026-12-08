"""Repository for transactional DocumentChunk, tsvector, and pgvector Embedding storage."""

from datetime import datetime
import uuid

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from app.models.knowledge import Document, DocumentChunk, Embedding, KnowledgeSource
from app.services.chunking.chunker import TextChunk


class ChunkEmbeddingRepository:
    """Manages chunks, pgvector embeddings, and FTS/vector retrieval queries."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def replace_document_chunks_and_embeddings(
        self,
        *,
        document_id: uuid.UUID,
        chunks: list[TextChunk],
        vectors: list[list[float]],
        model_name: str,
        model_version: str,
        dimension: int,
    ) -> int:
        """Atomically replace all chunks and embeddings for a document.

        Deleting existing DocumentChunk rows cascades to Embedding rows so stale
        vectors and duplicates are completely eliminated when re-indexing.
        """
        if len(chunks) != len(vectors):
            raise ValueError(
                f"Chunk count ({len(chunks)}) does not match embedding count ({len(vectors)})."
            )

        for idx, vec in enumerate(vectors):
            if len(vec) != dimension:
                raise ValueError(
                    f"Embedding at index {idx} has dimension {len(vec)}, expected {dimension}."
                )

        # Remove prior chunks/embeddings inside the same transaction
        self.db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        self.db.flush()

        for chunk, vec in zip(chunks, vectors, strict=True):
            chunk_row = DocumentChunk(
                document_id=document_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                token_count=chunk.token_count,
                page_number=chunk.page_number,
                section_heading=chunk.section_heading,
                chunk_metadata=chunk.metadata,
                search_vector=func.to_tsvector("english", chunk.content),
            )
            self.db.add(chunk_row)
            self.db.flush()

            emb_row = Embedding(
                chunk_id=chunk_row.id,
                model_name=model_name,
                model_version=model_version,
                dimension=dimension,
                embedding=vec,
            )
            self.db.add(emb_row)

        self.db.commit()
        return len(chunks)

    def list_chunks_for_document(self, document_id: uuid.UUID) -> list[DocumentChunk]:
        return list(
            self.db.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == document_id)
                .order_by(DocumentChunk.chunk_index.asc())
            ).scalars().all()
        )

    def has_current_embeddings(self, document_id: uuid.UUID, model_name: str) -> bool:
        """Return True if the document has at least one chunk embedded with model_name."""
        count = self.db.execute(
            select(func.count(Embedding.id))
            .join(DocumentChunk, Embedding.chunk_id == DocumentChunk.id)
            .where(
                DocumentChunk.document_id == document_id,
                Embedding.model_name == model_name,
            )
        ).scalar_one()
        return int(count or 0) > 0

    @staticmethod
    def _apply_search_filters(
        stmt: Select,
        *,
        source_id: uuid.UUID | None = None,
        source_ids: list[uuid.UUID] | None = None,
        file_extensions: list[str] | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> Select:
        """Apply shared authorized-source, file-type, and date-range filters."""
        stmt = stmt.where(KnowledgeSource.is_enabled.is_(True))
        if source_id is not None:
            stmt = stmt.where(Document.knowledge_source_id == source_id)
        if source_ids:
            stmt = stmt.where(Document.knowledge_source_id.in_(source_ids))
        if file_extensions:
            normalized_exts = [
                ext.lower() if ext.startswith(".") else f".{ext.lower()}"
                for ext in file_extensions
                if ext.strip()
            ]
            if normalized_exts:
                stmt = stmt.where(Document.file_extension.in_(normalized_exts))
        effective_doc_time = func.coalesce(Document.file_modified_at, Document.created_at)
        if date_from is not None:
            stmt = stmt.where(effective_doc_time >= date_from)
        if date_to is not None:
            stmt = stmt.where(effective_doc_time <= date_to)
        return stmt

    def vector_similarity_search(
        self,
        *,
        query_vector: list[float],
        top_k: int = 10,
        source_id: uuid.UUID | None = None,
        source_ids: list[uuid.UUID] | None = None,
        file_extensions: list[str] | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[tuple[DocumentChunk, Document, float]]:
        """Perform dense pgvector cosine similarity search over indexed chunks."""
        distance_expr = Embedding.embedding.cosine_distance(query_vector)
        similarity_expr = (1.0 - distance_expr).label("similarity")

        stmt = (
            select(DocumentChunk, Document, similarity_expr)
            .join(Embedding, Embedding.chunk_id == DocumentChunk.id)
            .join(Document, DocumentChunk.document_id == Document.id)
            .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
            .order_by(distance_expr.asc())
            .limit(top_k)
        )
        stmt = self._apply_search_filters(
            stmt,
            source_id=source_id,
            source_ids=source_ids,
            file_extensions=file_extensions,
            date_from=date_from,
            date_to=date_to,
        )

        rows = self.db.execute(stmt).all()
        return [(chunk, doc, float(score)) for chunk, doc, score in rows]

    def keyword_fts_search(
        self,
        *,
        query: str,
        top_k: int = 10,
        source_id: uuid.UUID | None = None,
        source_ids: list[uuid.UUID] | None = None,
        file_extensions: list[str] | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[tuple[DocumentChunk, Document, float]]:
        """Perform PostgreSQL GIN tsvector full-text search ranked with ts_rank_cd."""
        cleaned = query.strip()
        if not cleaned:
            return []

        ts_query = func.websearch_to_tsquery("english", cleaned)
        rank_expr = func.ts_rank_cd(DocumentChunk.search_vector, ts_query).label("fts_rank")

        stmt = (
            select(DocumentChunk, Document, rank_expr)
            .join(Document, DocumentChunk.document_id == Document.id)
            .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
            .where(DocumentChunk.search_vector.op("@@")(ts_query))
            .order_by(rank_expr.desc(), DocumentChunk.chunk_index.asc())
            .limit(top_k)
        )
        stmt = self._apply_search_filters(
            stmt,
            source_id=source_id,
            source_ids=source_ids,
            file_extensions=file_extensions,
            date_from=date_from,
            date_to=date_to,
        )

        rows = self.db.execute(stmt).all()
        return [(chunk, doc, float(score)) for chunk, doc, score in rows]
