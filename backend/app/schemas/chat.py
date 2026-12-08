"""Pydantic schemas for RAG Q&A, citations, and conversation persistence."""

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from app.schemas.search import SearchFiltersSchema


class CitationResponse(BaseModel):
    """Document/chunk citation attached to an assistant answer."""

    id: uuid.UUID
    reference_number: int | None = None
    document_id: uuid.UUID | None
    chunk_id: uuid.UUID | None
    file_name_snapshot: str
    file_path_snapshot: str
    page_number: int | None
    relevance_score: float | None
    excerpt: str


class ChatAskRequest(BaseModel):
    """Grounded RAG question request."""

    query: str = Field(..., min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    mode: Literal["hybrid", "keyword", "semantic"] = "hybrid"
    provider_preference: Literal["auto", "local", "cloud"] = "auto"
    top_k: int = Field(default=5, ge=1, le=20)
    candidate_k: int = Field(default=20, ge=5, le=60)
    use_reranker: bool = True
    temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    max_tokens: int = Field(default=768, ge=64, le=4096)
    filters: SearchFiltersSchema = Field(default_factory=SearchFiltersSchema)


class ChatAskResponse(BaseModel):
    """Grounded RAG answer with citations and insufficient-evidence flag."""

    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    query: str
    answer: str
    insufficient_evidence: bool
    grounding_reason: str
    provider_name: str | None
    model_name: str | None
    ai_mode: str = "local_only"
    route_reason: str = "local_only_default"
    token_usage: dict[str, Any]
    latency_ms: int
    citations: list[CitationResponse]


class MessageResponse(BaseModel):
    """Single persisted conversation message with citations."""

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    provider_name: str | None
    model_name: str | None
    token_usage: dict[str, Any]
    latency_ms: int | None
    created_at: datetime
    citations: list[CitationResponse] = Field(default_factory=list)


class ConversationCreateRequest(BaseModel):
    """Optional explicit conversation creation payload."""

    title: str = Field(default="New Conversation", min_length=1, max_length=255)


class ConversationUpdateRequest(BaseModel):
    """Rename a conversation."""

    title: str = Field(..., min_length=1, max_length=255)


class ConversationSummaryResponse(BaseModel):
    """Summary item for conversation history lists."""

    id: uuid.UUID
    title: str
    ai_mode: str
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ConversationDetailResponse(BaseModel):
    """Full conversation with chronological messages and citations."""

    id: uuid.UUID
    title: str
    ai_mode: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageResponse]
