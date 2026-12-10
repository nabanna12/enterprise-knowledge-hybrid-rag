"""Abstract AI provider contracts, streaming models, and normalized telemetry."""

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal


@dataclass(slots=True)
class ChatMessageInput:
    """Single prompt message passed to an AI provider."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(slots=True)
class ProviderHealth:
    """Health status of a configured local or server AI provider."""

    provider_name: str
    available: bool
    model_name: str
    detail: str


@dataclass(slots=True)
class InstalledModelInfo:
    """Metadata about a locally installed Ollama model."""

    name: str
    size_bytes: int = 0
    parameter_size: str | None = None
    quantization_level: str | None = None
    is_loaded: bool = False


@dataclass(slots=True)
class GenerationResult:
    """Normalized LLM generation output with provider, token, and timing telemetry."""

    content: str
    provider_name: str
    model_name: str
    token_usage: dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0
    load_duration_ms: int = 0
    first_token_ms: int = 0
    tokens_per_second: float = 0.0


@dataclass(slots=True)
class StreamChunk:
    """Incremental streaming token or terminal metadata emitted by a provider."""

    text: str
    done: bool = False
    provider_name: str = ""
    model_name: str = ""
    token_usage: dict[str, int] = field(default_factory=dict)
    load_duration_ms: int = 0
    first_token_ms: int = 0
    latency_ms: int = 0
    tokens_per_second: float = 0.0
    finish_reason: str | None = None


class AIProviderError(RuntimeError):
    """Raised when an AI provider fails or is unreachable."""


class AIProviderTimeoutError(AIProviderError):
    """Raised when an AI provider request exceeds its timeout budget."""


class AIProviderAuthError(AIProviderError):
    """Raised when remote authentication or authorization fails (non-retryable)."""


class AIProviderModelError(AIProviderError):
    """Raised when a configured provider model is retired, missing, or inaccessible (non-retryable)."""

    def __init__(
        self,
        message: str,
        *,
        model_name: str | None = None,
        available_models: list[str] | None = None,
        retired: bool = False,
    ) -> None:
        super().__init__(message)
        self.model_name = model_name
        self.available_models = available_models or []
        self.retired = retired


class BaseAIProvider(ABC):
    """Common interface implemented by local (Ollama) and remote server providers."""

    provider_name: str
    model_name: str
    supports_streaming: bool = True

    @abstractmethod
    def health_check(self) -> ProviderHealth:
        """Verify provider reachability and configured model availability."""

    @abstractmethod
    def generate(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        """Generate a single-shot completion from structured chat messages."""

    def generate_stream(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> Iterator[StreamChunk]:
        """Stream completion tokens; defaults to wrapping single-shot generation."""
        result = self.generate(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        yield StreamChunk(
            text=result.content,
            done=True,
            provider_name=result.provider_name,
            model_name=result.model_name,
            token_usage=result.token_usage,
            load_duration_ms=result.load_duration_ms,
            first_token_ms=result.first_token_ms or result.latency_ms,
            latency_ms=result.latency_ms,
            tokens_per_second=result.tokens_per_second,
            finish_reason="stop",
        )
