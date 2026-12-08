"""End-to-end RAG orchestration: retrieval, grounding check, prompt isolation, generation, and persistence."""

from dataclasses import dataclass, field
import time
import uuid

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import AppError, ProviderUnavailableError, ResourceNotFoundError
from app.repositories.chat import ConversationRepository
from app.repositories.operations import AuditLogRepository, ModelConfigRepository
from app.services.ai_providers.base import AIProviderError, BaseAIProvider, ChatMessageInput
from app.services.ai_providers.router import AIProviderRouter, ProviderPreference
from app.services.rag.grounding import (
    INSUFFICIENT_EVIDENCE_RESPONSE,
    EvidenceThresholds,
    assess_evidence_sufficiency,
)
from app.services.rag.prompts import build_rag_messages
from app.services.retrieval.hybrid import SearchMode, hybrid_search
from app.services.retrieval.models import RetrievalFilters


@dataclass(slots=True)
class RagAnswerResult:
    """Complete RAG response including persisted IDs, citations, and grounding metadata."""

    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID
    query: str
    answer: str
    insufficient_evidence: bool
    grounding_reason: str
    provider_name: str | None
    model_name: str | None
    token_usage: dict[str, int]
    latency_ms: int
    ai_mode: str = "local_only"
    route_reason: str = "local_only_default"
    citations: list[dict] = field(default_factory=list)


def _derive_title(query: str) -> str:
    collapsed = " ".join(query.split())
    if len(collapsed) <= 60:
        return collapsed
    return collapsed[:57].rstrip() + "..."


def _resolve_active_model_settings(db: Session) -> tuple[str, str, str, bool]:
    settings = get_settings()
    cfg = ModelConfigRepository(db).get_active()
    if cfg is not None:
        return (
            cfg.ai_mode,
            cfg.local_llm_model,
            cfg.cloud_llm_model,
            cfg.cloud_consent_granted,
        )
    return (
        settings.AI_MODE,
        settings.OLLAMA_MODEL,
        settings.OPENAI_MODEL,
        settings.OPENAI_CONSENT_GRANTED,
    )


def ask_knowledge_base(
    db: Session,
    query: str,
    *,
    conversation_id: uuid.UUID | None = None,
    mode: SearchMode = "hybrid",
    provider_preference: ProviderPreference = "auto",
    top_k: int = 5,
    candidate_k: int = 20,
    use_reranker: bool = True,
    filters: RetrievalFilters | None = None,
    temperature: float = 0.1,
    max_tokens: int = 768,
    max_context_tokens: int = 2600,
    thresholds: EvidenceThresholds | None = None,
    provider: BaseAIProvider | None = None,
) -> RagAnswerResult:
    """Run grounded RAG over authorized documents and persist messages + citations."""
    t0 = time.perf_counter()
    cleaned_query = query.strip()
    if not cleaned_query:
        raise AppError("Search query cannot be empty.")
    ai_mode, local_model, cloud_model, cloud_consent = _resolve_active_model_settings(db)

    if provider is None:
        selection = AIProviderRouter(
            ai_mode=ai_mode,
            local_model=local_model,
            cloud_model=cloud_model,
            cloud_consent_granted=cloud_consent,
        ).select(preference=provider_preference)
        active_provider = selection.provider
        route_reason = selection.route_reason
        fallback_used = selection.fallback_used
    else:
        active_provider = provider
        route_reason = "explicit_provider_override"
        fallback_used = False

    chat_repo = ConversationRepository(db)
    user = chat_repo.get_default_user()

    if conversation_id is not None:
        conv = chat_repo.get_by_id(conversation_id)
        if conv is None:
            raise ResourceNotFoundError(f"Conversation '{conversation_id}' was not found.")
    else:
        conv = chat_repo.create_conversation(
            user_id=user.id,
            title=_derive_title(cleaned_query),
            ai_mode=ai_mode,
        )

    user_msg = chat_repo.add_message(
        conversation_id=conv.id,
        role="user",
        content=cleaned_query,
    )

    prior_rows = chat_repo.list_recent_messages(
        conv.id,
        limit=6,
        exclude_message_id=user_msg.id,
    )
    history = [
        ChatMessageInput(
            role="assistant" if m.role == "assistant" else "user",
            content=m.content,
        )
        for m in prior_rows
        if m.role in ("user", "assistant")
    ]

    retrieval = hybrid_search(
        db,
        cleaned_query,
        mode=mode,
        top_k=top_k,
        candidate_k=candidate_k,
        use_reranker=use_reranker,
        filters=filters,
    )

    assessment = assess_evidence_sufficiency(retrieval, thresholds=thresholds)
    if not assessment.sufficient:
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        assistant_msg = chat_repo.add_message(
            conversation_id=conv.id,
            role="assistant",
            content=INSUFFICIENT_EVIDENCE_RESPONSE,
            provider_name="grounding_guard",
            model_name=None,
            token_usage={},
            latency_ms=elapsed_ms,
        )
        AuditLogRepository(db).record(
            action="rag.insufficient_evidence",
            resource_type="conversation",
            resource_id=str(conv.id),
            details={"reason": assessment.reason, "mode": mode},
        )
        return RagAnswerResult(
            conversation_id=conv.id,
            user_message_id=user_msg.id,
            assistant_message_id=assistant_msg.id,
            query=cleaned_query,
            answer=INSUFFICIENT_EVIDENCE_RESPONSE,
            insufficient_evidence=True,
            grounding_reason=assessment.reason,
            provider_name="grounding_guard",
            model_name=None,
            token_usage={},
            latency_ms=elapsed_ms,
            ai_mode=ai_mode,
            route_reason="grounding_guard_refusal",
            citations=[],
        )

    built_prompt = build_rag_messages(
        query=cleaned_query,
        hits=assessment.supporting_hits,
        history=history,
        max_context_tokens=max_context_tokens,
    )

    try:
        generation = active_provider.generate(
            built_prompt.messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except AIProviderError as exc:
        raise ProviderUnavailableError(str(exc)) from exc

    citation_payloads = [
        {
            "document_id": hit.document_id,
            "chunk_id": hit.chunk_id,
            "file_name_snapshot": hit.file_name,
            "file_path_snapshot": hit.file_path,
            "page_number": hit.page_number,
            "relevance_score": hit.final_score,
            "excerpt": hit.excerpt(),
        }
        for hit in built_prompt.included_hits
    ]

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    assistant_msg = chat_repo.add_message(
        conversation_id=conv.id,
        role="assistant",
        content=generation.content,
        provider_name=generation.provider_name,
        model_name=generation.model_name,
        token_usage=generation.token_usage,
        latency_ms=elapsed_ms,
    )
    saved_citations = chat_repo.add_citations(
        message_id=assistant_msg.id,
        citations=citation_payloads,
    )

    AuditLogRepository(db).record(
        action="rag.query_completed",
        resource_type="conversation",
        resource_id=str(conv.id),
        details={
            "provider": generation.provider_name,
            "model": generation.model_name,
            "ai_mode": ai_mode,
            "route_reason": route_reason,
            "fallback_used": fallback_used,
            "citations_count": len(saved_citations),
            "latency_ms": elapsed_ms,
        },
    )

    serialized_citations = [
        {
            "id": row.id,
            "reference_number": idx,
            "document_id": row.document_id,
            "chunk_id": row.chunk_id,
            "file_name_snapshot": row.file_name_snapshot,
            "file_path_snapshot": row.file_path_snapshot,
            "page_number": row.page_number,
            "relevance_score": row.relevance_score,
            "excerpt": row.excerpt,
        }
        for idx, row in enumerate(saved_citations, start=1)
    ]

    return RagAnswerResult(
        conversation_id=conv.id,
        user_message_id=user_msg.id,
        assistant_message_id=assistant_msg.id,
        query=cleaned_query,
        answer=generation.content,
        insufficient_evidence=False,
        grounding_reason=assessment.reason,
        provider_name=generation.provider_name,
        model_name=generation.model_name,
        token_usage=generation.token_usage,
        latency_ms=elapsed_ms,
        ai_mode=ai_mode,
        route_reason=route_reason,
        citations=serialized_citations,
    )
