"""AI provider routing policy for local_only, cloud_only, and hybrid modes."""

from dataclasses import dataclass
from typing import Literal

from app.core.exceptions import AppError, CloudConsentError, ProviderUnavailableError
from app.services.ai_providers.base import BaseAIProvider
from app.services.ai_providers.ollama_provider import OllamaProvider
from app.services.ai_providers.openai_provider import OpenAIProvider

AIMode = Literal["local_only", "cloud_only", "hybrid"]
ProviderPreference = Literal["auto", "local", "cloud"]


@dataclass(slots=True)
class ProviderSelection:
    """Resolved AI provider instance plus routing and consent metadata."""

    provider: BaseAIProvider
    ai_mode: str
    route_reason: str
    fallback_used: bool
    cloud_consent_granted: bool


class AIProviderRouter:
    """Resolves local vs. cloud AI providers while strictly enforcing privacy consent."""

    def __init__(
        self,
        *,
        ai_mode: str,
        local_model: str,
        cloud_model: str,
        cloud_consent_granted: bool,
        ollama_provider: OllamaProvider | None = None,
        openai_provider: OpenAIProvider | None = None,
    ) -> None:
        mode_aliases = {
            "local": "local_only",
            "cloud": "cloud_only",
            "server": "cloud_only",
            "auto": "hybrid",
        }
        self.ai_mode = mode_aliases.get((ai_mode or "").strip().lower(), ai_mode)
        self.local_model = local_model
        self.cloud_model = cloud_model
        self.cloud_consent_granted = cloud_consent_granted
        self._ollama = ollama_provider
        self._openai = openai_provider

    def _get_ollama(self) -> OllamaProvider:
        return self._ollama or OllamaProvider(model_name=self.local_model)

    def _get_openai(self) -> OpenAIProvider:
        if self._openai is not None:
            return self._openai
        return OpenAIProvider(
            model_name=self.cloud_model,
            consent_granted=self.cloud_consent_granted,
        )

    def _require_ready_openai(self) -> OpenAIProvider:
        openai = self._get_openai()
        if not openai.consent_granted:
            raise CloudConsentError(
                "Cloud AI inference is disabled until explicit user consent is granted."
            )
        if not openai.is_key_configured:
            raise ProviderUnavailableError(
                "OpenAI cloud inference selected, but OPENAI_API_KEY is not configured."
            )
        return openai

    def select(self, preference: ProviderPreference = "auto") -> ProviderSelection:
        """Select the provider governed by active ai_mode, consent, and preference."""
        if self.ai_mode == "local_only":
            if preference == "cloud":
                raise CloudConsentError(
                    "Cloud provider cannot be used while AI mode is set to 'local_only'."
                )
            return ProviderSelection(
                provider=self._get_ollama(),
                ai_mode=self.ai_mode,
                route_reason="local_only_default",
                fallback_used=False,
                cloud_consent_granted=self.cloud_consent_granted,
            )

        if self.ai_mode == "cloud_only":
            if preference == "local":
                raise AppError(
                    "Local provider cannot be forced while AI mode is set to 'cloud_only'."
                )
            openai = self._require_ready_openai()
            return ProviderSelection(
                provider=openai,
                ai_mode=self.ai_mode,
                route_reason="cloud_only_active",
                fallback_used=False,
                cloud_consent_granted=openai.consent_granted,
            )

        if self.ai_mode == "hybrid":
            if preference == "local":
                return ProviderSelection(
                    provider=self._get_ollama(),
                    ai_mode=self.ai_mode,
                    route_reason="hybrid_local_explicit",
                    fallback_used=False,
                    cloud_consent_granted=self.cloud_consent_granted,
                )
            if preference == "cloud":
                openai = self._require_ready_openai()
                return ProviderSelection(
                    provider=openai,
                    ai_mode=self.ai_mode,
                    route_reason="hybrid_cloud_explicit",
                    fallback_used=False,
                    cloud_consent_granted=openai.consent_granted,
                )

            ollama = self._get_ollama()
            ollama_health = ollama.health_check()
            if ollama_health.available:
                return ProviderSelection(
                    provider=ollama,
                    ai_mode=self.ai_mode,
                    route_reason="hybrid_local_primary",
                    fallback_used=False,
                    cloud_consent_granted=self.cloud_consent_granted,
                )

            openai = self._get_openai()
            if openai.consent_granted and openai.is_key_configured:
                return ProviderSelection(
                    provider=openai,
                    ai_mode=self.ai_mode,
                    route_reason="hybrid_cloud_fallback",
                    fallback_used=True,
                    cloud_consent_granted=openai.consent_granted,
                )

            raise ProviderUnavailableError(
                f"Local Ollama unavailable ({ollama_health.detail}) and cloud fallback is "
                "disabled (requires explicit consent and configured OPENAI_API_KEY)."
            )

        raise AppError(f"Unsupported AI mode '{self.ai_mode}'.")
