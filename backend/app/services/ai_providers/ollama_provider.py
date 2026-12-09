"""Local Ollama AI provider implementation (zero external network calls)."""

from collections.abc import Iterator
import json
import time

import httpx

from app.config import get_settings
from app.services.ai_providers.base import (
    AIProviderError,
    AIProviderTimeoutError,
    BaseAIProvider,
    ChatMessageInput,
    GenerationResult,
    InstalledModelInfo,
    ProviderHealth,
    StreamChunk,
)


def _ns_to_ms(ns: int | float | None) -> int:
    if not ns:
        return 0
    return int(round(float(ns) / 1_000_000.0))


def _compute_tps(completion_tokens: int, eval_duration_ns: int | float | None, latency_ms: int) -> float:
    if completion_tokens <= 0:
        return 0.0
    if eval_duration_ns and float(eval_duration_ns) > 0:
        return round(completion_tokens / (float(eval_duration_ns) / 1_000_000_000.0), 2)
    if latency_ms > 0:
        return round(completion_tokens / (latency_ms / 1000.0), 2)
    return 0.0


class OllamaProvider(BaseAIProvider):
    """Calls local Ollama HTTP API on 127.0.0.1 for private on-device generation."""

    provider_name = "ollama"
    supports_streaming = True

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model_name: str | None = None,
        timeout_seconds: int | None = None,
        keep_alive: str | None = None,
        num_ctx: int | None = None,
        num_thread: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.OLLAMA_BASE_URL).rstrip("/")
        self.model_name = model_name or settings.OLLAMA_MODEL
        self.timeout_seconds = timeout_seconds or settings.OLLAMA_TIMEOUT_SECONDS
        self.keep_alive = settings.OLLAMA_KEEP_ALIVE if keep_alive is None else keep_alive
        self.num_ctx = settings.OLLAMA_NUM_CTX if num_ctx is None else num_ctx
        self.num_thread = settings.OLLAMA_NUM_THREAD if num_thread is None else num_thread
        self._transport = transport

    def _build_client(self, timeout: float) -> httpx.Client:
        if self._transport is not None:
            return httpx.Client(trust_env=False, timeout=timeout, transport=self._transport)
        return httpx.Client(trust_env=False, timeout=timeout)

    def list_loaded_models(self) -> list[str]:
        """Return currently resident model tags from Ollama /api/ps."""
        try:
            with self._build_client(3.0) as client:
                resp = client.get(f"{self.base_url}/api/ps")
                resp.raise_for_status()
                return [
                    str(m.get("name", ""))
                    for m in resp.json().get("models", [])
                    if m.get("name")
                ]
        except Exception:
            return []

    def get_installed_models_info(self) -> list[InstalledModelInfo]:
        """Return installed local Ollama models with size and quantization metadata."""
        loaded = set(self.list_loaded_models())
        with self._build_client(5.0) as client:
            resp = client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            rows = resp.json().get("models", [])

        result: list[InstalledModelInfo] = []
        for row in rows:
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            details = row.get("details") or {}
            result.append(
                InstalledModelInfo(
                    name=name,
                    size_bytes=int(row.get("size") or 0),
                    parameter_size=details.get("parameter_size"),
                    quantization_level=details.get("quantization_level"),
                    is_loaded=name in loaded,
                )
            )
        return result

    def list_local_models(self) -> list[str]:
        """Return installed local Ollama model tags from /api/tags."""
        return [m.name for m in self.get_installed_models_info()]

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
                detail=f"Ollama unreachable: {type(exc).__name__}",
            )

    def _build_payload(
        self,
        messages: list[ChatMessageInput],
        *,
        stream: bool,
        temperature: float,
        max_tokens: int,
    ) -> dict:
        options: dict[str, int | float] = {
            "temperature": temperature,
            "num_predict": max_tokens,
            "num_ctx": self.num_ctx,
        }
        if self.num_thread and self.num_thread > 0:
            options["num_thread"] = self.num_thread
        return {
            "model": self.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": stream,
            "keep_alive": self.keep_alive,
            "options": options,
        }

    def generate(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        payload = self._build_payload(
            messages,
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        t0 = time.perf_counter()
        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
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
        load_ms = _ns_to_ms(data.get("load_duration"))
        tps = _compute_tps(completion_tokens, data.get("eval_duration"), elapsed_ms)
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
            load_duration_ms=load_ms,
            first_token_ms=elapsed_ms,
            tokens_per_second=tps,
        )

    def generate_stream(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> Iterator[StreamChunk]:
        payload = self._build_payload(
            messages,
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        t0 = time.perf_counter()
        first_token_ms = 0
        emitted_any_text = False

        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as resp:
                    resp.raise_for_status()
                    for raw_line in resp.iter_lines():
                        if not raw_line:
                            continue
                        try:
                            event = json.loads(raw_line)
                        except json.JSONDecodeError as exc:
                            raise AIProviderError(
                                "Local Ollama returned malformed streaming JSON."
                            ) from exc

                        if event.get("error"):
                            raise AIProviderError(f"Local Ollama stream error: {event['error']}")

                        msg = event.get("message") or {}
                        token_text = str(msg.get("content") or "")
                        is_done = bool(event.get("done"))

                        if token_text and first_token_ms == 0:
                            first_token_ms = int((time.perf_counter() - t0) * 1000)
                        if token_text:
                            emitted_any_text = True

                        if is_done:
                            elapsed_ms = int((time.perf_counter() - t0) * 1000)
                            prompt_tokens = int(event.get("prompt_eval_count") or 0)
                            completion_tokens = int(event.get("eval_count") or 0)
                            load_ms = _ns_to_ms(event.get("load_duration"))
                            tps = _compute_tps(
                                completion_tokens,
                                event.get("eval_duration"),
                                elapsed_ms,
                            )
                            yield StreamChunk(
                                text=token_text,
                                done=True,
                                provider_name=self.provider_name,
                                model_name=self.model_name,
                                token_usage={
                                    "prompt_tokens": prompt_tokens,
                                    "completion_tokens": completion_tokens,
                                    "total_tokens": prompt_tokens + completion_tokens,
                                },
                                load_duration_ms=load_ms,
                                first_token_ms=first_token_ms or elapsed_ms,
                                latency_ms=elapsed_ms,
                                tokens_per_second=tps,
                                finish_reason=str(event.get("done_reason") or "stop"),
                            )
                            return

                        if token_text:
                            yield StreamChunk(
                                text=token_text,
                                done=False,
                                provider_name=self.provider_name,
                                model_name=self.model_name,
                                first_token_ms=first_token_ms,
                            )
            if not emitted_any_text:
                raise AIProviderError("Local Ollama stream ended without generating content.")
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                f"Local Ollama stream timed out after {self.timeout_seconds}s."
            ) from exc
        except AIProviderError:
            raise
        except Exception as exc:
            raise AIProviderError(
                f"Local Ollama streaming failed for '{self.model_name}': {type(exc).__name__}"
            ) from exc
