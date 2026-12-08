"""Unit tests for Phase 7 OpenAI consent guards, hybrid AI routing, and non-secret schemas."""

import pytest

from app.core.exceptions import AppError, CloudConsentError, ProviderUnavailableError
from app.schemas.settings import AISettingsResponse
from app.services.ai_providers.base import AIProviderError, ChatMessageInput
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.openai_provider import OpenAIProvider
from app.services.ai_providers.router import AIProviderRouter


def test_openai_provider_blocks_without_consent_or_key() -> None:
    no_consent = OpenAIProvider(
        api_key="sk-test-secret-key-123456",
        model_name="gpt-4o-mini",
        consent_granted=False,
    )
    health = no_consent.health_check()
    assert health.available is False
    assert "consent" in health.detail.lower()
    with pytest.raises(AIProviderError, match="consent"):
        no_consent.generate([ChatMessageInput(role="user", content="hello")])

    no_key = OpenAIProvider(
        api_key="",
        model_name="gpt-4o-mini",
        consent_granted=True,
    )
    assert no_key.is_key_configured is False
    assert no_key.health_check().available is False
    with pytest.raises(AIProviderError, match="OPENAI_API_KEY"):
        no_key.generate([ChatMessageInput(role="user", content="hello")])


def test_router_local_only_blocks_cloud_and_selects_ollama() -> None:
    ollama = OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest")
    openai = OpenAIProvider(api_key="sk-test-secret", consent_granted=True)
    router = AIProviderRouter(
        ai_mode="local_only",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=ollama,
        openai_provider=openai,
    )

    selection = router.select("auto")
    assert selection.provider.provider_name == "ollama"
    assert selection.route_reason == "local_only_default"
    assert selection.fallback_used is False

    with pytest.raises(CloudConsentError):
        router.select("cloud")


def test_router_cloud_only_enforces_consent_and_key() -> None:
    ollama = OllamaProvider(base_url="http://127.0.0.1:11434", model_name="llama3.2:latest")

    no_consent_router = AIProviderRouter(
        ai_mode="cloud_only",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=False,
        ollama_provider=ollama,
        openai_provider=OpenAIProvider(api_key="sk-test-secret", consent_granted=False),
    )
    with pytest.raises(CloudConsentError):
        no_consent_router.select("auto")

    no_key_router = AIProviderRouter(
        ai_mode="cloud_only",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=ollama,
        openai_provider=OpenAIProvider(api_key="", consent_granted=True),
    )
    with pytest.raises(ProviderUnavailableError):
        no_key_router.select("auto")

    ready_router = AIProviderRouter(
        ai_mode="cloud_only",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=ollama,
        openai_provider=OpenAIProvider(api_key="sk-test-secret", consent_granted=True),
    )
    with pytest.raises(AppError):
        ready_router.select("local")

    selection = ready_router.select("auto")
    assert selection.provider.provider_name == "openai"
    assert selection.route_reason == "cloud_only_active"


def test_router_hybrid_prefers_local_and_falls_back_only_with_consent() -> None:
    unreachable_ollama = OllamaProvider(
        base_url="http://127.0.0.1:59998",
        model_name="llama3.2:latest",
    )

    no_consent_router = AIProviderRouter(
        ai_mode="hybrid",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=False,
        ollama_provider=unreachable_ollama,
        openai_provider=OpenAIProvider(api_key="sk-test-secret", consent_granted=False),
    )
    with pytest.raises(ProviderUnavailableError):
        no_consent_router.select("auto")

    consented_router = AIProviderRouter(
        ai_mode="hybrid",
        local_model="llama3.2:latest",
        cloud_model="gpt-4o-mini",
        cloud_consent_granted=True,
        ollama_provider=unreachable_ollama,
        openai_provider=OpenAIProvider(api_key="sk-test-secret", consent_granted=True),
    )
    fallback = consented_router.select("auto")
    assert fallback.provider.provider_name == "openai"
    assert fallback.fallback_used is True
    assert fallback.route_reason == "hybrid_cloud_fallback"


def test_settings_schema_never_exposes_secret_api_key() -> None:
    fields = set(AISettingsResponse.model_fields.keys())
    assert "openai_key_configured" in fields
    assert "openai_api_key" not in fields
    assert "OPENAI_API_KEY" not in fields
