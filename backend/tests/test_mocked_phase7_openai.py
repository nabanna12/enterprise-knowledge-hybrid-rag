"""Mocked integration tests for Phase 7 OpenAI HTTP client and hybrid cloud fallback.

NOTE: These tests intentionally use httpx.MockTransport instead of external OpenAI servers.
"""

import json
from pathlib import Path

import httpx
import pytest

from app.database import SessionLocal
from app.repositories.chat import ConversationRepository
from app.repositories.knowledge import KnowledgeSourceRepository
from app.services.ai_providers.base import AIProviderError, ChatMessageInput
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.openai_provider import OpenAIProvider
from app.services.ai_providers.router import AIProviderRouter
from app.services.orchestration.ingestion import run_source_ingestion
from app.services.rag.pipeline import ask_knowledge_base


def test_mocked_openai_provider_chat_completion_and_sanitized_errors() -> None:
    captured_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_auth.append(request.headers.get("authorization", ""))
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gpt-4o-mini"}]})
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            assert body["model"] == "gpt-4o-mini"
            assert body["messages"][0]["role"] == "system"
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [
                        {"message": {"role": "assistant", "content": "Stipend is 850 USD [1]."}}
                    ],
                    "usage": {
                        "prompt_tokens": 42,
                        "completion_tokens": 8,
                        "total_tokens": 50,
                    },
                },
            )
        return httpx.Response(404, json={"error": "not found"})

    secret_key = "sk-mocked-super-secret-value"
    provider = OpenAIProvider(
        api_key=secret_key,
        model_name="gpt-4o-mini",
        consent_granted=True,
        transport=httpx.MockTransport(handler),
    )

    health = provider.health_check(verify_remote=True)
    assert health.available is True

    result = provider.generate(
        [
            ChatMessageInput(role="system", content="Ground strictly."),
            ChatMessageInput(role="user", content="What is the stipend?"),
        ]
    )
    assert result.provider_name == "openai"
    assert result.model_name == "gpt-4o-mini"
    assert "850 USD" in result.content
    assert result.token_usage["total_tokens"] == 50
    assert captured_auth[0] == f"Bearer {secret_key}"

    # Verify HTTP 401/429 never leak the secret key in raised exceptions
    def error_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Bad key {secret_key}"}})

    bad_provider = OpenAIProvider(
        api_key=secret_key,
        model_name="gpt-4o-mini",
        consent_granted=True,
        transport=httpx.MockTransport(error_handler),
    )
    with pytest.raises(AIProviderError) as exc_info:
        bad_provider.generate([ChatMessageInput(role="user", content="test")])
    assert "HTTP 401" in str(exc_info.value)
    assert secret_key not in str(exc_info.value)


def test_mocked_hybrid_cloud_fallback_end_to_end_rag(tmp_path: Path) -> None:
    folder = tmp_path / "mocked_cloud_docs"
    folder.mkdir()
    (folder / "travel_policy.txt").write_text(
        "# Travel Allowance\n\nMeal per-diem during client travel is 75 USD per day.",
        encoding="utf-8",
    )

    def openai_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "The meal per-diem is 75 USD per day [1].",
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 55, "completion_tokens": 11, "total_tokens": 66},
                },
            )
        return httpx.Response(404)

    unreachable_ollama = OllamaProvider(
        base_url="http://127.0.0.1:59997",
        model_name="llama3.2:latest",
    )
    mocked_openai = OpenAIProvider(
        api_key="sk-mocked-cloud-key",
        model_name="gpt-4o-mini",
        consent_granted=True,
        transport=httpx.MockTransport(openai_handler),
    )
    selection = AIProviderRouter(
        ai_mode="hybrid",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=unreachable_ollama,
        openai_provider=mocked_openai,
    ).select("auto")
    assert selection.fallback_used is True

    with SessionLocal() as db:
        source_repo = KnowledgeSourceRepository(db)
        chat_repo = ConversationRepository(db)
        user = chat_repo.get_default_user()
        source = source_repo.create(
            organization_id=user.organization_id,
            name="Mocked Cloud RAG Source",
            folder_path=str(folder),
            auto_sync=False,
        )
        conv_id = None
        try:
            run_source_ingestion(db, source.id)
            rag_result = ask_knowledge_base(
                db,
                "What is the meal per-diem during client travel?",
                provider=selection.provider,
            )
            conv_id = rag_result.conversation_id
            assert rag_result.insufficient_evidence is False
            assert rag_result.provider_name == "openai"
            assert rag_result.model_name == "gpt-4o-mini"
            assert "75 USD" in rag_result.answer
            assert len(rag_result.citations) >= 1
            assert rag_result.citations[0]["file_name_snapshot"] == "travel_policy.txt"
        finally:
            if conv_id is not None:
                conv = chat_repo.get_by_id(conv_id)
                if conv is not None:
                    chat_repo.delete(conv)
            src = source_repo.get_by_id(source.id)
            if src is not None:
                source_repo.delete(src)
