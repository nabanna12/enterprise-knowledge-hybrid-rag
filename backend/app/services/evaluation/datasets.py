"""Evaluation dataset management, graded relevance labeling, and candidate inspection."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Literal, Protocol
import uuid

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ConflictError, ResourceNotFoundError
from app.models.knowledge import Document, DocumentChunk, Embedding, KnowledgeSource
from app.services.retrieval.hybrid import EmbedderProtocol, keyword_search, semantic_search
from app.services.retrieval.models import RetrievalFilters

QueryCategory = Literal[
    "exact_keyword",
    "semantic_paraphrased",
    "technical",
    "multi_concept",
    "unanswerable",
]

QUERY_CATEGORIES: tuple[QueryCategory, ...] = (
    "exact_keyword",
    "semantic_paraphrased",
    "technical",
    "multi_concept",
    "unanswerable",
)

RelevanceGrade = Literal[0, 1, 2, 3]

RELEVANCE_GRADE_LABELS: dict[int, str] = {
    0: "Not relevant",
    1: "Partially relevant",
    2: "Relevant",
    3: "Highly relevant",
}

QuerySourceType = Literal["human", "imported", "suggested"]

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def validate_relevance_grade(grade: int) -> RelevanceGrade:
    """Validate that a relevance grade strictly belongs to {0, 1, 2, 3}."""
    if isinstance(grade, bool) or grade not in (0, 1, 2, 3):
        raise AppError(
            f"Invalid relevance grade '{grade}'. Allowed grades: 0 (Not relevant), "
            "1 (Partially relevant), 2 (Relevant), 3 (Highly relevant)."
        )
    return grade  # type: ignore[return-value]


@dataclass(slots=True)
class EvaluationRelevanceLabelRecord:
    """Graded relevance judgment linking an evaluation query to a specific chunk."""

    id: uuid.UUID
    query_id: uuid.UUID
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    relevance_grade: RelevanceGrade
    notes: str | None = None
    verified_by: str = "human"
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)


@dataclass(slots=True)
class EvaluationQueryRecord:
    """Ground-truth evaluation query with category, expected docs, and graded chunk labels."""

    id: uuid.UUID
    dataset_id: uuid.UUID
    query_code: str
    query_text: str
    category: QueryCategory
    expected_document_ids: list[uuid.UUID] = field(default_factory=list)
    relevance_labels: list[EvaluationRelevanceLabelRecord] = field(default_factory=list)
    notes: str | None = None
    is_verified: bool = True
    source: QuerySourceType = "human"
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)

    @property
    def is_unanswerable(self) -> bool:
        return self.category == "unanswerable"

    def positive_chunk_ids(self, *, min_grade: int = 1) -> set[uuid.UUID]:
        """Return chunk IDs whose verified relevance grade >= min_grade."""
        return {
            lbl.chunk_id
            for lbl in self.relevance_labels
            if lbl.relevance_grade >= min_grade
        }

    def relevance_grade_map(self) -> dict[uuid.UUID, int]:
        """Map each labeled chunk ID to its highest recorded relevance grade."""
        grades: dict[uuid.UUID, int] = {}
        for lbl in self.relevance_labels:
            prev = grades.get(lbl.chunk_id)
            if prev is None or lbl.relevance_grade > prev:
                grades[lbl.chunk_id] = int(lbl.relevance_grade)
        return grades

    @property
    def approved_for_benchmark(self) -> bool:
        """True only when verified by a human and either unanswerable or positively labeled."""
        if not self.is_verified:
            return False
        if self.is_unanswerable:
            return True
        return bool(self.positive_chunk_ids() or self.expected_document_ids)


@dataclass(slots=True)
class EvaluationDatasetRecord:
    """Versioned collection of ground-truth queries and relevance judgments."""

    id: uuid.UUID
    name: str
    description: str | None = None
    version: int = 1
    queries: list[EvaluationQueryRecord] = field(default_factory=list)
    created_at: datetime = field(default_factory=_utcnow)
    updated_at: datetime = field(default_factory=_utcnow)


@dataclass(slots=True)
class CorpusReadinessReport:
    """Honest diagnostic check of available indexed enterprise documents & chunks."""

    indexed_document_count: int
    indexed_chunk_count: int
    embedded_chunk_count: int
    sufficient_for_evaluation: bool
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CandidateChunkForLabeling:
    """Retrieved/browsed document chunk presented to a human reviewer for 0..3 labeling."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    file_name: str
    file_path: str
    chunk_index: int
    page_number: int | None
    section_heading: str | None
    excerpt: str
    content: str
    matched_by: list[str]
    existing_grade: RelevanceGrade | None = None


@dataclass(slots=True)
class SuggestedQueryCandidate:
    """Non-authoritative question draft extracted from real chunks (never pre-verified)."""

    query_text: str
    category: QueryCategory
    source_document_id: uuid.UUID
    source_chunk_id: uuid.UUID
    file_name: str
    rationale: str
    is_verified: bool = False
    requires_human_verification: bool = True


@dataclass(slots=True)
class DatasetValidationSummary:
    """Validation breakdown verifying dataset readiness without fabricating missing labels."""

    dataset_id: uuid.UUID
    dataset_version: int
    total_queries: int
    verified_queries: int
    unverified_queries: int
    queries_by_category: dict[str, int]
    queries_missing_positive_labels: list[str]
    ready_for_benchmark: bool
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Portable JSON Import / Export Schemas (Strict Validation)
# ---------------------------------------------------------------------------


class ExportRelevanceLabelSchema(BaseModel):
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    relevance_grade: int = Field(..., ge=0, le=3)
    notes: str | None = None
    verified_by: str = "human"


class ExportQuerySchema(BaseModel):
    query_code: str | None = Field(default=None, max_length=32)
    query_text: str = Field(..., min_length=2, max_length=2000)
    category: QueryCategory
    expected_document_ids: list[uuid.UUID] = Field(default_factory=list)
    relevance_labels: list[ExportRelevanceLabelSchema] = Field(default_factory=list)
    notes: str | None = None
    is_verified: bool = True
    source: QuerySourceType = "imported"

    @field_validator("query_text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Query text must contain at least 2 non-whitespace characters.")
        return cleaned


class EvaluationDatasetExportSchema(BaseModel):
    schema_version: str = "1.0"
    name: str = Field(..., min_length=2, max_length=160)
    description: str | None = None
    version: int = Field(default=1, ge=1)
    exported_at: datetime | None = None
    queries: list[ExportQuerySchema] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Persistence Store Abstraction (Swappable for PostgreSQL ORM in Phase 5)
# ---------------------------------------------------------------------------


class DatasetStore(Protocol):
    """Storage interface allowing in-memory, JSON-file, or SQLAlchemy repositories."""

    def create(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord: ...
    def get(self, dataset_id: uuid.UUID) -> EvaluationDatasetRecord | None: ...
    def list_all(self) -> list[EvaluationDatasetRecord]: ...
    def save(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord: ...
    def delete(self, dataset_id: uuid.UUID) -> bool: ...


class InMemoryDatasetStore:
    """Thread-safe in-memory store useful for isolated unit testing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[uuid.UUID, EvaluationDatasetRecord] = {}

    def create(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord:
        with self._lock:
            self._items[dataset.id] = dataset
            return dataset

    def get(self, dataset_id: uuid.UUID) -> EvaluationDatasetRecord | None:
        with self._lock:
            return self._items.get(dataset_id)

    def list_all(self) -> list[EvaluationDatasetRecord]:
        with self._lock:
            return sorted(
                self._items.values(),
                key=lambda item: item.created_at,
                reverse=True,
            )

    def save(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord:
        with self._lock:
            self._items[dataset.id] = dataset
            return dataset

    def delete(self, dataset_id: uuid.UUID) -> bool:
        with self._lock:
            return self._items.pop(dataset_id, None) is not None


class JsonFileDatasetStore:
    """Atomic JSON file persistence for pre-migration storage in Phases 2-4."""

    def __init__(self, file_path: Path) -> None:
        self.file_path = file_path
        self._lock = threading.Lock()

    def _serialize(self, items: dict[uuid.UUID, EvaluationDatasetRecord]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        for ds in items.values():
            payload.append(
                {
                    "id": str(ds.id),
                    "name": ds.name,
                    "description": ds.description,
                    "version": ds.version,
                    "created_at": ds.created_at.isoformat(),
                    "updated_at": ds.updated_at.isoformat(),
                    "queries": [
                        {
                            "id": str(q.id),
                            "dataset_id": str(q.dataset_id),
                            "query_code": q.query_code,
                            "query_text": q.query_text,
                            "category": q.category,
                            "expected_document_ids": [str(d) for d in q.expected_document_ids],
                            "notes": q.notes,
                            "is_verified": q.is_verified,
                            "source": q.source,
                            "created_at": q.created_at.isoformat(),
                            "updated_at": q.updated_at.isoformat(),
                            "relevance_labels": [
                                {
                                    "id": str(lbl.id),
                                    "query_id": str(lbl.query_id),
                                    "document_id": str(lbl.document_id),
                                    "chunk_id": str(lbl.chunk_id),
                                    "relevance_grade": lbl.relevance_grade,
                                    "notes": lbl.notes,
                                    "verified_by": lbl.verified_by,
                                    "created_at": lbl.created_at.isoformat(),
                                    "updated_at": lbl.updated_at.isoformat(),
                                }
                                for lbl in q.relevance_labels
                            ],
                        }
                        for q in ds.queries
                    ],
                }
            )
        return payload

    def _deserialize(self, raw_list: list[dict[str, Any]]) -> dict[uuid.UUID, EvaluationDatasetRecord]:
        out: dict[uuid.UUID, EvaluationDatasetRecord] = {}
        for item in raw_list:
            ds_id = uuid.UUID(item["id"])
            queries: list[EvaluationQueryRecord] = []
            for q_raw in item.get("queries", []):
                q_id = uuid.UUID(q_raw["id"])
                labels = [
                    EvaluationRelevanceLabelRecord(
                        id=uuid.UUID(l_raw["id"]),
                        query_id=q_id,
                        document_id=uuid.UUID(l_raw["document_id"]),
                        chunk_id=uuid.UUID(l_raw["chunk_id"]),
                        relevance_grade=validate_relevance_grade(int(l_raw["relevance_grade"])),
                        notes=l_raw.get("notes"),
                        verified_by=l_raw.get("verified_by", "human"),
                        created_at=datetime.fromisoformat(l_raw["created_at"]),
                        updated_at=datetime.fromisoformat(l_raw["updated_at"]),
                    )
                    for l_raw in q_raw.get("relevance_labels", [])
                ]
                queries.append(
                    EvaluationQueryRecord(
                        id=q_id,
                        dataset_id=ds_id,
                        query_code=q_raw["query_code"],
                        query_text=q_raw["query_text"],
                        category=q_raw["category"],
                        expected_document_ids=[uuid.UUID(d) for d in q_raw.get("expected_document_ids", [])],
                        relevance_labels=labels,
                        notes=q_raw.get("notes"),
                        is_verified=bool(q_raw.get("is_verified", True)),
                        source=q_raw.get("source", "human"),
                        created_at=datetime.fromisoformat(q_raw["created_at"]),
                        updated_at=datetime.fromisoformat(q_raw["updated_at"]),
                    )
                )
            out[ds_id] = EvaluationDatasetRecord(
                id=ds_id,
                name=item["name"],
                description=item.get("description"),
                version=int(item.get("version", 1)),
                queries=queries,
                created_at=datetime.fromisoformat(item["created_at"]),
                updated_at=datetime.fromisoformat(item["updated_at"]),
            )
        return out

    def _load_locked(self) -> dict[uuid.UUID, EvaluationDatasetRecord]:
        if not self.file_path.is_file():
            return {}
        raw = json.loads(self.file_path.read_text(encoding="utf-8"))
        return self._deserialize(raw if isinstance(raw, list) else [])

    def _write_locked(self, items: dict[uuid.UUID, EvaluationDatasetRecord]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._serialize(items), indent=2), encoding="utf-8")
        tmp.replace(self.file_path)

    def create(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord:
        with self._lock:
            items = self._load_locked()
            items[dataset.id] = dataset
            self._write_locked(items)
            return dataset

    def get(self, dataset_id: uuid.UUID) -> EvaluationDatasetRecord | None:
        with self._lock:
            return self._load_locked().get(dataset_id)

    def list_all(self) -> list[EvaluationDatasetRecord]:
        with self._lock:
            items = list(self._load_locked().values())
            items.sort(key=lambda item: item.created_at, reverse=True)
            return items

    def save(self, dataset: EvaluationDatasetRecord) -> EvaluationDatasetRecord:
        with self._lock:
            items = self._load_locked()
            items[dataset.id] = dataset
            self._write_locked(items)
            return dataset

    def delete(self, dataset_id: uuid.UUID) -> bool:
        with self._lock:
            items = self._load_locked()
            removed = items.pop(dataset_id, None) is not None
            if removed:
                self._write_locked(items)
            return removed


# ---------------------------------------------------------------------------
# Service Layer
# ---------------------------------------------------------------------------


class EvaluationDatasetService:
    """Manages versioned ground-truth datasets, queries, and 0..3 relevance judgments."""

    def __init__(self, store: DatasetStore | None = None) -> None:
        self.store: DatasetStore = store or InMemoryDatasetStore()

    def _require_dataset(self, dataset_id: uuid.UUID) -> EvaluationDatasetRecord:
        dataset = self.store.get(dataset_id)
        if dataset is None:
            raise ResourceNotFoundError(f"Evaluation dataset '{dataset_id}' was not found.")
        return dataset

    @staticmethod
    def _require_query(dataset: EvaluationDatasetRecord, query_id: uuid.UUID) -> EvaluationQueryRecord:
        for query in dataset.queries:
            if query.id == query_id:
                return query
        raise ResourceNotFoundError(f"Evaluation query '{query_id}' was not found in dataset.")

    @staticmethod
    def _next_query_code(dataset: EvaluationDatasetRecord) -> str:
        used = {q.query_code for q in dataset.queries}
        idx = len(dataset.queries) + 1
        while f"Q{idx:02d}" in used:
            idx += 1
        return f"Q{idx:02d}"

    @staticmethod
    def _touch_dataset(dataset: EvaluationDatasetRecord, *, bump_version: bool) -> None:
        dataset.updated_at = _utcnow()
        if bump_version:
            dataset.version += 1

    def create_dataset(
        self,
        *,
        name: str,
        description: str | None = None,
    ) -> EvaluationDatasetRecord:
        cleaned = " ".join((name or "").split())
        if len(cleaned) < 2:
            raise AppError("Dataset name must be at least 2 characters.")
        for existing in self.store.list_all():
            if existing.name.strip().lower() == cleaned.lower():
                raise ConflictError(f"Evaluation dataset '{cleaned}' already exists.")
        now = _utcnow()
        dataset = EvaluationDatasetRecord(
            id=uuid.uuid4(),
            name=cleaned,
            description=description.strip() if description and description.strip() else None,
            version=1,
            created_at=now,
            updated_at=now,
        )
        return self.store.create(dataset)

    def list_datasets(self) -> list[EvaluationDatasetRecord]:
        return self.store.list_all()

    def get_dataset(self, dataset_id: uuid.UUID) -> EvaluationDatasetRecord:
        return self._require_dataset(dataset_id)

    def update_dataset(
        self,
        dataset_id: uuid.UUID,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> EvaluationDatasetRecord:
        dataset = self._require_dataset(dataset_id)
        changed = False
        if name is not None:
            cleaned = " ".join(name.split())
            if len(cleaned) < 2:
                raise AppError("Dataset name must be at least 2 characters.")
            for existing in self.store.list_all():
                if existing.id != dataset.id and existing.name.strip().lower() == cleaned.lower():
                    raise ConflictError(f"Evaluation dataset '{cleaned}' already exists.")
            dataset.name = cleaned
            changed = True
        if description is not None:
            dataset.description = description.strip() if description.strip() else None
            changed = True
        if changed:
            self._touch_dataset(dataset, bump_version=False)
            self.store.save(dataset)
        return dataset

    def delete_dataset(self, dataset_id: uuid.UUID) -> None:
        if not self.store.delete(dataset_id):
            raise ResourceNotFoundError(f"Evaluation dataset '{dataset_id}' was not found.")

    def add_query(
        self,
        dataset_id: uuid.UUID,
        *,
        query_text: str,
        category: QueryCategory,
        expected_document_ids: list[uuid.UUID] | None = None,
        notes: str | None = None,
        is_verified: bool | None = None,
        source: QuerySourceType = "human",
        query_code: str | None = None,
    ) -> EvaluationQueryRecord:
        dataset = self._require_dataset(dataset_id)
        if category not in QUERY_CATEGORIES:
            raise AppError(
                f"Invalid query category '{category}'. Allowed: {', '.join(QUERY_CATEGORIES)}."
            )
        cleaned_text = " ".join((query_text or "").split())
        if len(cleaned_text) < 2:
            raise AppError("Query text must contain at least 2 characters.")
        for existing in dataset.queries:
            if existing.query_text.strip().lower() == cleaned_text.lower():
                raise ConflictError(f"Query '{cleaned_text}' already exists in this dataset.")

        # Suggestions NEVER become ground truth automatically.
        resolved_verified = False if source == "suggested" else (True if is_verified is None else bool(is_verified))
        doc_ids = list(dict.fromkeys(expected_document_ids or []))
        if category == "unanswerable" and doc_ids:
            raise AppError(
                "Unanswerable queries cannot specify expected_document_ids. Remove expected documents or choose another category."
            )

        now = _utcnow()
        code = query_code.strip() if query_code and query_code.strip() else self._next_query_code(dataset)
        query = EvaluationQueryRecord(
            id=uuid.uuid4(),
            dataset_id=dataset.id,
            query_code=code,
            query_text=cleaned_text,
            category=category,
            expected_document_ids=doc_ids,
            notes=notes.strip() if notes and notes.strip() else None,
            is_verified=resolved_verified,
            source=source,
            created_at=now,
            updated_at=now,
        )
        dataset.queries.append(query)
        self._touch_dataset(dataset, bump_version=True)
        self.store.save(dataset)
        return query

    def update_query(
        self,
        dataset_id: uuid.UUID,
        query_id: uuid.UUID,
        *,
        query_text: str | None = None,
        category: QueryCategory | None = None,
        expected_document_ids: list[uuid.UUID] | None = None,
        notes: str | None = None,
        is_verified: bool | None = None,
    ) -> EvaluationQueryRecord:
        dataset = self._require_dataset(dataset_id)
        query = self._require_query(dataset, query_id)

        if query_text is not None:
            cleaned_text = " ".join(query_text.split())
            if len(cleaned_text) < 2:
                raise AppError("Query text must contain at least 2 characters.")
            for existing in dataset.queries:
                if existing.id != query.id and existing.query_text.strip().lower() == cleaned_text.lower():
                    raise ConflictError(f"Query '{cleaned_text}' already exists in this dataset.")
            query.query_text = cleaned_text

        next_category = category if category is not None else query.category
        if next_category not in QUERY_CATEGORIES:
            raise AppError(f"Invalid query category '{next_category}'.")

        if next_category == "unanswerable" and query.positive_chunk_ids():
            raise AppError(
                "Cannot mark query as 'unanswerable' while it still has positively judged relevance labels (grade >= 1)."
            )
        next_docs = (
            list(dict.fromkeys(expected_document_ids))
            if expected_document_ids is not None
            else query.expected_document_ids
        )
        if next_category == "unanswerable" and next_docs:
            raise AppError("Unanswerable queries cannot retain expected_document_ids.")

        query.category = next_category
        query.expected_document_ids = next_docs
        if notes is not None:
            query.notes = notes.strip() if notes.strip() else None
        if is_verified is not None:
            query.is_verified = bool(is_verified)

        query.updated_at = _utcnow()
        self._touch_dataset(dataset, bump_version=True)
        self.store.save(dataset)
        return query

    def verify_query(
        self,
        dataset_id: uuid.UUID,
        query_id: uuid.UUID,
        *,
        verified: bool = True,
    ) -> EvaluationQueryRecord:
        """Explicitly mark a query as human-verified (or unverified)."""
        return self.update_query(dataset_id, query_id, is_verified=verified)

    def delete_query(self, dataset_id: uuid.UUID, query_id: uuid.UUID) -> None:
        dataset = self._require_dataset(dataset_id)
        before = len(dataset.queries)
        dataset.queries = [q for q in dataset.queries if q.id != query_id]
        if len(dataset.queries) == before:
            raise ResourceNotFoundError(f"Evaluation query '{query_id}' was not found.")
        self._touch_dataset(dataset, bump_version=True)
        self.store.save(dataset)

    def upsert_relevance_label(
        self,
        dataset_id: uuid.UUID,
        query_id: uuid.UUID,
        *,
        chunk_id: uuid.UUID,
        document_id: uuid.UUID,
        relevance_grade: int,
        notes: str | None = None,
        verified_by: str = "human",
    ) -> EvaluationRelevanceLabelRecord:
        dataset = self._require_dataset(dataset_id)
        query = self._require_query(dataset, query_id)
        valid_grade = validate_relevance_grade(relevance_grade)

        if query.is_unanswerable and valid_grade > 0:
            raise AppError(
                "Unanswerable queries cannot be assigned positive relevance labels (grade >= 1)."
            )

        now = _utcnow()
        cleaned_notes = notes.strip() if notes and notes.strip() else None
        existing = next((lbl for lbl in query.relevance_labels if lbl.chunk_id == chunk_id), None)
        if existing is not None:
            existing.document_id = document_id
            existing.relevance_grade = valid_grade
            existing.notes = cleaned_notes
            existing.verified_by = verified_by.strip() or "human"
            existing.updated_at = now
            target = existing
        else:
            target = EvaluationRelevanceLabelRecord(
                id=uuid.uuid4(),
                query_id=query.id,
                document_id=document_id,
                chunk_id=chunk_id,
                relevance_grade=valid_grade,
                notes=cleaned_notes,
                verified_by=verified_by.strip() or "human",
                created_at=now,
                updated_at=now,
            )
            query.relevance_labels.append(target)

        if valid_grade >= 1 and document_id not in query.expected_document_ids:
            query.expected_document_ids.append(document_id)

        query.updated_at = now
        self._touch_dataset(dataset, bump_version=True)
        self.store.save(dataset)
        return target

    def delete_relevance_label(
        self,
        dataset_id: uuid.UUID,
        query_id: uuid.UUID,
        chunk_id: uuid.UUID,
    ) -> None:
        dataset = self._require_dataset(dataset_id)
        query = self._require_query(dataset, query_id)
        before = len(query.relevance_labels)
        query.relevance_labels = [lbl for lbl in query.relevance_labels if lbl.chunk_id != chunk_id]
        if len(query.relevance_labels) == before:
            raise ResourceNotFoundError(f"Relevance label for chunk '{chunk_id}' was not found.")
        query.updated_at = _utcnow()
        self._touch_dataset(dataset, bump_version=True)
        self.store.save(dataset)

    def list_approved_queries(self, dataset_id: uuid.UUID) -> list[EvaluationQueryRecord]:
        """Return only human-verified queries safe for reproducible benchmarking."""
        dataset = self._require_dataset(dataset_id)
        return [q for q in dataset.queries if q.is_verified]

    def export_dataset_json(self, dataset_id: uuid.UUID) -> dict[str, Any]:
        dataset = self._require_dataset(dataset_id)
        schema = EvaluationDatasetExportSchema(
            name=dataset.name,
            description=dataset.description,
            version=dataset.version,
            exported_at=_utcnow(),
            queries=[
                ExportQuerySchema(
                    query_code=q.query_code,
                    query_text=q.query_text,
                    category=q.category,
                    expected_document_ids=q.expected_document_ids,
                    notes=q.notes,
                    is_verified=q.is_verified,
                    source=q.source,
                    relevance_labels=[
                        ExportRelevanceLabelSchema(
                            document_id=lbl.document_id,
                            chunk_id=lbl.chunk_id,
                            relevance_grade=lbl.relevance_grade,
                            notes=lbl.notes,
                            verified_by=lbl.verified_by,
                        )
                        for lbl in q.relevance_labels
                    ],
                )
                for q in dataset.queries
            ],
        )
        return schema.model_dump(mode="json")

    def import_dataset_json(
        self,
        raw_payload: dict[str, Any],
        *,
        name_override: str | None = None,
    ) -> EvaluationDatasetRecord:
        try:
            parsed = EvaluationDatasetExportSchema.model_validate(raw_payload)
        except Exception as exc:
            raise AppError(f"Invalid dataset import JSON: {exc}") from exc

        dataset = self.create_dataset(
            name=name_override or parsed.name,
            description=parsed.description,
        )
        for q_in in parsed.queries:
            created_q = self.add_query(
                dataset.id,
                query_text=q_in.query_text,
                category=q_in.category,
                expected_document_ids=q_in.expected_document_ids,
                notes=q_in.notes,
                is_verified=(False if q_in.source == "suggested" else q_in.is_verified),
                source=q_in.source,
                query_code=q_in.query_code,
            )
            for lbl in q_in.relevance_labels:
                self.upsert_relevance_label(
                    dataset.id,
                    created_q.id,
                    chunk_id=lbl.chunk_id,
                    document_id=lbl.document_id,
                    relevance_grade=lbl.relevance_grade,
                    notes=lbl.notes,
                    verified_by=lbl.verified_by,
                )
        return self._require_dataset(dataset.id)

    def assess_corpus_readiness(self, db: Session) -> CorpusReadinessReport:
        """Inspect active indexed documents, chunks, and 384-dim embeddings without faking data."""
        indexed_docs = int(
            db.execute(
                select(func.count(func.distinct(Document.id)))
                .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
                .join(DocumentChunk, DocumentChunk.document_id == Document.id)
                .where(KnowledgeSource.is_enabled.is_(True))
            ).scalar_one()
            or 0
        )
        indexed_chunks = int(
            db.execute(
                select(func.count(DocumentChunk.id))
                .join(Document, DocumentChunk.document_id == Document.id)
                .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
                .where(KnowledgeSource.is_enabled.is_(True))
            ).scalar_one()
            or 0
        )
        embedded_chunks = int(
            db.execute(
                select(func.count(Embedding.id))
                .join(DocumentChunk, Embedding.chunk_id == DocumentChunk.id)
                .join(Document, DocumentChunk.document_id == Document.id)
                .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
                .where(KnowledgeSource.is_enabled.is_(True))
            ).scalar_one()
            or 0
        )

        warnings: list[str] = []
        if indexed_docs == 0 or indexed_chunks == 0:
            warnings.append(
                "No indexed enterprise documents or chunks were found. Add and index knowledge sources before running evaluation."
            )
        elif indexed_docs < 2:
            warnings.append(
                f"Only {indexed_docs} indexed document is present; multi-concept and cross-document comparisons may be limited."
            )
        if indexed_chunks > 0 and embedded_chunks < indexed_chunks:
            warnings.append(
                f"Only {embedded_chunks}/{indexed_chunks} chunks have dense embeddings stored; reindex affected documents before benchmarking semantic search."
            )

        sufficient = indexed_docs >= 1 and indexed_chunks >= 1 and embedded_chunks >= 1
        return CorpusReadinessReport(
            indexed_document_count=indexed_docs,
            indexed_chunk_count=indexed_chunks,
            embedded_chunk_count=embedded_chunks,
            sufficient_for_evaluation=sufficient,
            warnings=warnings,
        )

    def validate_dataset(
        self,
        dataset_id: uuid.UUID,
        *,
        db: Session | None = None,
    ) -> DatasetValidationSummary:
        dataset = self._require_dataset(dataset_id)
        by_category: dict[str, int] = {cat: 0 for cat in QUERY_CATEGORIES}
        verified_count = 0
        unverified_count = 0
        missing_pos: list[str] = []

        for q in dataset.queries:
            by_category[q.category] = by_category.get(q.category, 0) + 1
            if q.is_verified:
                verified_count += 1
                if not q.is_unanswerable and not q.positive_chunk_ids() and not q.expected_document_ids:
                    missing_pos.append(q.query_code)
            else:
                unverified_count += 1

        warnings: list[str] = []
        if verified_count == 0:
            warnings.append("Dataset contains no verified ground-truth queries.")
        elif verified_count < 10:
            warnings.append(
                f"Dataset currently has {verified_count} verified queries; consider 25-30 queries for stronger experimental conclusions."
            )
        if unverified_count > 0:
            warnings.append(
                f"{unverified_count} suggested/unverified queries will be excluded until verified by a human."
            )
        if missing_pos:
            warnings.append(
                f"{len(missing_pos)} verified query(ies) lack positive chunk relevance judgments or expected documents: {', '.join(missing_pos[:8])}."
            )

        corpus_ok = True
        if db is not None:
            corpus = self.assess_corpus_readiness(db)
            corpus_ok = corpus.sufficient_for_evaluation
            warnings.extend(corpus.warnings)

        ready = verified_count > 0 and corpus_ok
        return DatasetValidationSummary(
            dataset_id=dataset.id,
            dataset_version=dataset.version,
            total_queries=len(dataset.queries),
            verified_queries=verified_count,
            unverified_queries=unverified_count,
            queries_by_category=by_category,
            queries_missing_positive_labels=missing_pos,
            ready_for_benchmark=ready,
            warnings=warnings,
        )

    def find_candidate_chunks_for_labeling(
        self,
        db: Session,
        *,
        query_text: str,
        dataset_id: uuid.UUID | None = None,
        query_id: uuid.UUID | None = None,
        top_k: int = 12,
        include_semantic: bool = True,
        embedder: EmbedderProtocol | None = None,
    ) -> list[CandidateChunkForLabeling]:
        """Surface existing indexed chunks so a human reviewer can inspect & grade them 0..3."""
        cleaned = " ".join((query_text or "").split())
        if len(cleaned) < 2:
            raise AppError("Query text must contain at least 2 characters to inspect candidate chunks.")

        existing_grades: dict[uuid.UUID, int] = {}
        if dataset_id is not None and query_id is not None:
            ds = self._require_dataset(dataset_id)
            q = self._require_query(ds, query_id)
            existing_grades = q.relevance_grade_map()

        merged: dict[uuid.UUID, CandidateChunkForLabeling] = {}
        filters = RetrievalFilters()

        try:
            kw_hits = keyword_search(db, cleaned, top_k=top_k, filters=filters)
        except Exception:
            kw_hits = []

        for hit in kw_hits:
            merged[hit.chunk_id] = CandidateChunkForLabeling(
                chunk_id=hit.chunk_id,
                document_id=hit.document_id,
                file_name=hit.file_name,
                file_path=hit.file_path,
                chunk_index=hit.chunk_index,
                page_number=hit.page_number,
                section_heading=hit.section_heading,
                excerpt=hit.excerpt(320),
                content=hit.content,
                matched_by=list(hit.matched_by or ["keyword"]),
                existing_grade=existing_grades.get(hit.chunk_id),  # type: ignore[arg-type]
            )

        if include_semantic:
            try:
                sem_hits = semantic_search(
                    db,
                    cleaned,
                    top_k=top_k,
                    filters=filters,
                    embedder=embedder,
                )
            except Exception:
                sem_hits = []
            for hit in sem_hits:
                if hit.chunk_id in merged:
                    if "semantic" not in merged[hit.chunk_id].matched_by:
                        merged[hit.chunk_id].matched_by.append("semantic")
                else:
                    merged[hit.chunk_id] = CandidateChunkForLabeling(
                        chunk_id=hit.chunk_id,
                        document_id=hit.document_id,
                        file_name=hit.file_name,
                        file_path=hit.file_path,
                        chunk_index=hit.chunk_index,
                        page_number=hit.page_number,
                        section_heading=hit.section_heading,
                        excerpt=hit.excerpt(320),
                        content=hit.content,
                        matched_by=list(hit.matched_by or ["semantic"]),
                        existing_grade=existing_grades.get(hit.chunk_id),  # type: ignore[arg-type]
                    )

        # Fallback: include browseable chunks if FTS/semantic returned few results
        if len(merged) < min(5, top_k):
            rows = db.execute(
                select(DocumentChunk, Document)
                .join(Document, DocumentChunk.document_id == Document.id)
                .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
                .where(KnowledgeSource.is_enabled.is_(True))
                .order_by(Document.file_name.asc(), DocumentChunk.chunk_index.asc())
                .limit(top_k)
            ).all()
            for chunk, doc in rows:
                if chunk.id in merged:
                    continue
                collapsed = " ".join(chunk.content.split())
                excerpt = collapsed if len(collapsed) <= 320 else collapsed[:317].rstrip() + "..."
                merged[chunk.id] = CandidateChunkForLabeling(
                    chunk_id=chunk.id,
                    document_id=doc.id,
                    file_name=doc.file_name,
                    file_path=doc.file_path,
                    chunk_index=chunk.chunk_index,
                    page_number=chunk.page_number,
                    section_heading=chunk.section_heading,
                    excerpt=excerpt,
                    content=chunk.content,
                    matched_by=["browse"],
                    existing_grade=existing_grades.get(chunk.id),  # type: ignore[arg-type]
                )

        return list(merged.values())[:top_k]

    def suggest_candidate_queries(
        self,
        db: Session,
        *,
        max_suggestions: int = 5,
    ) -> tuple[list[SuggestedQueryCandidate], list[str]]:
        """Draft unverified candidate questions from real indexed chunk headings/statements.

        IMPORTANT: Returned items ALWAYS have `is_verified=False` and are NOT inserted
        into any dataset as ground truth until a human reviews, selects chunks, and saves.
        """
        readiness = self.assess_corpus_readiness(db)
        if readiness.indexed_document_count == 0 or readiness.indexed_chunk_count < 2:
            warnings = list(readiness.warnings)
            if not warnings:
                warnings.append(
                    "Insufficient indexed chunks to suggest candidate questions; please add or author evaluation queries manually."
                )
            return [], warnings

        rows = db.execute(
            select(DocumentChunk, Document)
            .join(Document, DocumentChunk.document_id == Document.id)
            .join(KnowledgeSource, Document.knowledge_source_id == KnowledgeSource.id)
            .where(KnowledgeSource.is_enabled.is_(True))
            .order_by(Document.file_name.asc(), DocumentChunk.chunk_index.asc())
            .limit(max_suggestions * 4)
        ).all()

        suggestions: list[SuggestedQueryCandidate] = []
        seen_texts: set[str] = set()
        for chunk, doc in rows:
            if len(suggestions) >= max_suggestions:
                break
            heading = (chunk.section_heading or "").strip()
            snippet = ""
            for part in _SENTENCE_SPLIT_RE.split(chunk.content or ""):
                cleaned = " ".join(part.split())
                if 28 <= len(cleaned) <= 140:
                    snippet = cleaned.rstrip(".!?")
                    break

            if heading and len(heading) >= 4:
                q_text = f"What details are documented about {heading} in {doc.file_name}?"
                cat: QueryCategory = "exact_keyword"
                rationale = f"Derived from section heading '{heading}' in '{doc.file_name}'; verify and grade relevant chunks manually."
            elif snippet:
                q_text = f"How does the documentation describe: {snippet}?"
                cat = "semantic_paraphrased"
                rationale = f"Drafted from chunk {chunk.chunk_index} in '{doc.file_name}'; human verification required before evaluation."
            else:
                continue

            norm = q_text.lower()
            if norm in seen_texts:
                continue
            seen_texts.add(norm)
            suggestions.append(
                SuggestedQueryCandidate(
                    query_text=q_text,
                    category=cat,
                    source_document_id=doc.id,
                    source_chunk_id=chunk.id,
                    file_name=doc.file_name,
                    rationale=rationale,
                    is_verified=False,
                    requires_human_verification=True,
                )
            )

        warnings = list(readiness.warnings)
        if not suggestions:
            warnings.append(
                "Could not reliably extract candidate question drafts from existing chunks; author evaluation queries manually."
            )
        return suggestions, warnings
