"""Authenticated RAG Q&A and conversation persistence API endpoints."""

import uuid

from fastapi import APIRouter, Query, status

from app.api.dependencies import DbSession, LocalAuthToken
from app.core.exceptions import ResourceNotFoundError
from app.repositories.chat import ConversationRepository
from app.schemas.chat import (
    ChatAskRequest,
    ChatAskResponse,
    CitationResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    ConversationUpdateRequest,
    MessageResponse,
)
from app.services.rag.pipeline import ask_knowledge_base
from app.services.retrieval.models import RetrievalFilters

chat_router = APIRouter(prefix="/chat", tags=["RAG Chat"])
conversations_router = APIRouter(prefix="/conversations", tags=["Conversations"])


def _serialize_conversation_detail(conv) -> ConversationDetailResponse:
    ordered_messages = sorted(
        conv.messages,
        key=lambda m: (m.created_at, 0 if m.role == "user" else 1),
    )
    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        ai_mode=conv.ai_mode,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[
            MessageResponse(
                id=msg.id,
                conversation_id=msg.conversation_id,
                role=msg.role,
                content=msg.content,
                provider_name=msg.provider_name,
                model_name=msg.model_name,
                token_usage=msg.token_usage,
                latency_ms=msg.latency_ms,
                created_at=msg.created_at,
                citations=[
                    CitationResponse(
                        id=cit.id,
                        reference_number=idx,
                        document_id=cit.document_id,
                        chunk_id=cit.chunk_id,
                        file_name_snapshot=cit.file_name_snapshot,
                        file_path_snapshot=cit.file_path_snapshot,
                        page_number=cit.page_number,
                        relevance_score=cit.relevance_score,
                        excerpt=cit.excerpt,
                    )
                    for idx, cit in enumerate(msg.citations, start=1)
                ],
            )
            for msg in ordered_messages
        ],
    )


@chat_router.post("", response_model=ChatAskResponse)
def ask_rag_chat(
    payload: ChatAskRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> ChatAskResponse:
    """Answer a question using hybrid RAG with prompt isolation, citations, and persistence."""
    filters = RetrievalFilters(
        source_ids=payload.filters.source_ids,
        file_extensions=payload.filters.file_extensions,
        date_from=payload.filters.date_from,
        date_to=payload.filters.date_to,
    )
    result = ask_knowledge_base(
        db,
        payload.query,
        conversation_id=payload.conversation_id,
        mode=payload.mode,
        provider_preference=payload.provider_preference,
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        use_reranker=payload.use_reranker,
        filters=filters,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
    )
    return ChatAskResponse(
        conversation_id=result.conversation_id,
        user_message_id=result.user_message_id,
        assistant_message_id=result.assistant_message_id,
        query=result.query,
        answer=result.answer,
        insufficient_evidence=result.insufficient_evidence,
        grounding_reason=result.grounding_reason,
        provider_name=result.provider_name,
        model_name=result.model_name,
        ai_mode=result.ai_mode,
        route_reason=result.route_reason,
        token_usage=result.token_usage,
        latency_ms=result.latency_ms,
        citations=[CitationResponse(**cit) for cit in result.citations],
    )


@conversations_router.get("", response_model=list[ConversationSummaryResponse])
def list_conversations(
    db: DbSession,
    _: LocalAuthToken,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[ConversationSummaryResponse]:
    """List persisted RAG conversations ordered by most recently updated."""
    repo = ConversationRepository(db)
    user = repo.get_default_user()
    _, items = repo.list_conversations(user_id=user.id, limit=limit, offset=offset)
    return [
        ConversationSummaryResponse(
            id=conv.id,
            title=conv.title,
            ai_mode=conv.ai_mode,
            message_count=repo.count_messages(conv.id),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )
        for conv in items
    ]


@conversations_router.post(
    "",
    response_model=ConversationSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: ConversationCreateRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> ConversationSummaryResponse:
    """Create a new empty conversation session."""
    repo = ConversationRepository(db)
    user = repo.get_default_user()
    conv = repo.create_conversation(user_id=user.id, title=payload.title)
    return ConversationSummaryResponse(
        id=conv.id,
        title=conv.title,
        ai_mode=conv.ai_mode,
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@conversations_router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> ConversationDetailResponse:
    """Retrieve a conversation with all messages and grounded citations."""
    conv = ConversationRepository(db).get_by_id(conversation_id)
    if conv is None:
        raise ResourceNotFoundError(f"Conversation '{conversation_id}' was not found.")
    return _serialize_conversation_detail(conv)


@conversations_router.patch("/{conversation_id}", response_model=ConversationSummaryResponse)
def update_conversation(
    conversation_id: uuid.UUID,
    payload: ConversationUpdateRequest,
    db: DbSession,
    _: LocalAuthToken,
) -> ConversationSummaryResponse:
    """Rename an existing conversation."""
    repo = ConversationRepository(db)
    conv = repo.get_by_id(conversation_id)
    if conv is None:
        raise ResourceNotFoundError(f"Conversation '{conversation_id}' was not found.")
    conv = repo.update_title(conv, payload.title)
    return ConversationSummaryResponse(
        id=conv.id,
        title=conv.title,
        ai_mode=conv.ai_mode,
        message_count=repo.count_messages(conv.id),
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@conversations_router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    db: DbSession,
    _: LocalAuthToken,
) -> None:
    """Delete a conversation and cascade-remove its messages and citations."""
    repo = ConversationRepository(db)
    conv = repo.get_by_id(conversation_id)
    if conv is None:
        raise ResourceNotFoundError(f"Conversation '{conversation_id}' was not found.")
    repo.delete(conv)
