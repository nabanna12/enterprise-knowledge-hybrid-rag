"""OpenAI cloud AI provider implementation with strict consent and key-isolation guards."""

import time

import httpx

from app.config import get_settings
from app.services.ai_providers.base import (
    AIProviderError,
    BaseAIProvider,
    ChatMessageInput,
    GenerationResult,
    ProviderHealth,
)


class OpenAIProvider(BaseAIProvider):
    """Calls OpenAI Chat Completions API only when explicit user consent is granted."""

    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str | None = None,
        timeout_seconds: int | None = None,
        consent_granted: bool | None = None,
        base_url: str = "https://api.openai.com/v1",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self._api_key = (settings.OPENAI_API_KEY if api_key is None else api_key).strip()
        self.model_name = (model_name or settings.OPENAI_MODEL).strip()
        self.timeout_seconds = timeout_seconds or settings.OPENAI_TIMEOUT_SECONDS
        self.consent_granted = (
            settings.OPENAI_CONSENT_GRANTED if consent_granted is None else consent_granted
        )
        self.base_url = base_url.rstrip("/")
        self._transport = transport

    @property
    def is_key_configured(self) -> bool:
        """Return True when a non-empty backend API key is present without exposing it."""
        return bool(self._api_key)

    def _build_client(self, timeout: float) -> httpx.Client:
        if self._transport is not None:
            return httpx.Client(
                trust_env=False,
                timeout=timeout,
                transport=self._transport,
            )
        return httpx.Client(trust_env=False, timeout=timeout)

    def health_check(self, *, verify_remote: bool = False) -> ProviderHealth:
        if not self.consent_granted:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="Cloud AI disabled: explicit user consent has not been granted.",
            )
        if not self._api_key:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="OpenAI API key is not configured on the backend.",
            )
        if not verify_remote:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=True,
                model_name=self.model_name,
                detail="OpenAI consented and backend API key configured.",
            )

        try:
            with self._build_client(5.0) as client:
                resp = client.get(
                    f"{self.base_url}/models",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
                resp.raise_for_status()
            return ProviderHealth(
                provider_name=self.provider_name,
                available=True,
                model_name=self.model_name,
                detail="OpenAI API reachable and credentials accepted.",
            )
        except httpx.HTTPStatusError as exc:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=f"OpenAI API rejected probe with HTTP {exc.response.status_code}.",
            )
        except Exception as exc:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=f"OpenAI API unreachable: {type(exc).__name__}",
            )

    def generate(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        if not self.consent_granted:
            raise AIProviderError(
                "OpenAI cloud inference blocked: explicit user consent has not been granted."
            )
        if not self._api_key:
            raise AIProviderError(
                "OpenAI cloud inference unavailable: OPENAI_API_KEY is not configured."
            )

        payload = {
            "model": self.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        t0 = time.perf_counter()
        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                f"OpenAI model '{self.model_name}' timed out after {self.timeout_seconds}s."
            ) from exc
        except httpx.HTTPStatusError as exc:
            status_code = exc.response.status_code
            raise AIProviderError(
                f"OpenAI request failed with HTTP {status_code} for model '{self.model_name}'."
            ) from exc
        except Exception as exc:
            raise AIProviderError(
                f"OpenAI generation failed for '{self.model_name}': {type(exc).__name__}"
            ) from exc

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        choices = data.get("choices") or []
        first_message = (choices[0].get("message") if choices else None) or {}
        content = str(first_message.get("content") or "").strip()
        if not content:
            raise AIProviderError("OpenAI returned an empty completion response.")

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        return GenerationResult(
            content=content,
            provider_name=self.provider_name,
            model_name=str(data.get("model") or self.model_name),
            token_usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            latency_ms=elapsed_ms,
        )
