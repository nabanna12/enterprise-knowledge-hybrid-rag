"""ORM model registry for SQLAlchemy and Alembic."""

from app.database import Base
from app.models.chat import Citation, Conversation, Message
from app.models.evaluation import (
    BenchmarkConfiguration,
    BenchmarkMetricSummary,
    BenchmarkQueryResult,
    BenchmarkRun,
    EvaluationDataset,
    EvaluationQuery,
    EvaluationRelevanceLabel,
    LiveComparisonRelevanceLabel,
    LiveSearchComparison,
)
from app.models.knowledge import Document, DocumentChunk, Embedding, KnowledgeSource
from app.models.operations import AuditLog, IngestionJob, ModelConfig
from app.models.organization import Organization, User

__all__ = [
    "Base",
    "Organization",
    "User",
    "KnowledgeSource",
    "Document",
    "DocumentChunk",
    "Embedding",
    "Conversation",
    "Message",
    "Citation",
    "IngestionJob",
    "ModelConfig",
    "AuditLog",
    "EvaluationDataset",
    "EvaluationQuery",
    "EvaluationRelevanceLabel",
    "LiveSearchComparison",
    "LiveComparisonRelevanceLabel",
    "BenchmarkRun",
    "BenchmarkConfiguration",
    "BenchmarkQueryResult",
    "BenchmarkMetricSummary",
]
