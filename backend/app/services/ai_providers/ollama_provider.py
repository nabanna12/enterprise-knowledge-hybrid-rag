"""Local Ollama AI provider implementation (zero external network calls)."""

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


class OllamaProvider(BaseAIProvider):
    """Calls local Ollama HTTP API on 127.0.0.1 for private on-device generation."""

    provider_name = "ollama"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model_name: str | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.model_name = model_name or settings.OLLAMA_MODEL
        self.timeout_seconds = timeout_seconds or settings.OLLAMA_TIMEOUT_SECONDS

    def list_local_models(self) -> list[str]:
        """Return installed local Ollama model tags from /api/tags."""
        with httpx.Client(trust_env=False, timeout=5.0) as client:
            resp = client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            return [
                str(m.get("name", ""))
                for m in resp.json().get("models", [])
                if m.get("name")
            ]

    def health_check(self) -> ProviderHealth:
        try:
            models = self.list_local_models()
            has_model = any(
                m == self.model_name or m.startswith(f"{self.model_name}:")
                for m in models
            )
            if has_model:
                return ProviderHealth(
                    provider_name=self.provider_name,
                    available=True,
                    model_name=self.model_name,
                    detail="Ollama reachable and model available",
                )
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=f"Ollama running, but model '{self.model_name}' not found locally",
            )
        except Exception as exc:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=f"Ollama unreachable: {exc}",
            )

    def generate(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        payload = {
            "model": self.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        t0 = time.perf_counter()
        try:
            with httpx.Client(trust_env=False, timeout=float(self.timeout_seconds)) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                f"Local Ollama model '{self.model_name}' timed out after {self.timeout_seconds}s."
            ) from exc
        except Exception as exc:
            raise AIProviderError(
                f"Local Ollama generation failed for '{self.model_name}': {exc}"
            ) from exc

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        message_obj = data.get("message") or {}
        content = str(message_obj.get("content") or "").strip()
        if not content:
            raise AIProviderError("Local Ollama returned an empty response.")

        prompt_tokens = int(data.get("prompt_eval_count") or 0)
        completion_tokens = int(data.get("eval_count") or 0)
        return GenerationResult(
            content=content,
            provider_name=self.provider_name,
            model_name=self.model_name,
            token_usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            latency_ms=elapsed_ms,
        )
