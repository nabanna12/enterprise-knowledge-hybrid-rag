"""Abstract AI provider contracts and structured generation models."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal


@dataclass(slots=True)
class ChatMessageInput:
    """Single prompt message passed to an AI provider."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(slots=True)
class ProviderHealth:
    """Health status of a configured local or cloud AI provider."""

    provider_name: str
    available: bool
    model_name: str
    detail: str


@dataclass(slots=True)
class GenerationResult:
    """Normalized LLM generation output with provider and token telemetry."""

    content: str
    provider_name: str
    model_name: str
    token_usage: dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0


class AIProviderError(RuntimeError):
    """Raised when an AI provider fails or is unreachable."""


class BaseAIProvider(ABC):
    """Common interface implemented by local (Ollama) and cloud (OpenAI) providers."""

    provider_name: str
    model_name: str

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
        """Generate a completion from structured chat messages."""
