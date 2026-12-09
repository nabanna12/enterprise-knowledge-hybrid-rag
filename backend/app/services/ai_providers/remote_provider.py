"""Remote FastAPI LLM inference provider with HTTPS, bearer auth, SSE streaming, and optional AES-GCM."""

import base64
from collections.abc import Iterator
import json
import os
import time
from urllib.parse import urlparse

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import httpx

from app.config import get_settings
from app.services.ai_providers.base import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderTimeoutError,
    BaseAIProvider,
    ChatMessageInput,
    GenerationResult,
    ProviderHealth,
    StreamChunk,
)


def _encrypt_payload_aes_gcm(raw_key_b64: str, plaintext_obj: dict) -> dict[str, str]:
    """Encrypt JSON payload using AES-256-GCM when an explicit application-level key is configured."""
    try:
        key = base64.b64decode(raw_key_b64, validate=True)
    except Exception as exc:
        raise AIProviderError("Invalid base64 REMOTE_LLM_PAYLOAD_ENCRYPTION_KEY.") from exc
    if len(key) not in (16, 24, 32):
        raise AIProviderError("REMOTE_LLM_PAYLOAD_ENCRYPTION_KEY must decode to 16, 24, or 32 bytes.")

    nonce = os.urandom(12)
    aes = AESGCM(key)
    plaintext = json.dumps(plaintext_obj, separators=(",", ":")).encode("utf-8")
    ciphertext = aes.encrypt(nonce, plaintext, None)
    return {
        "alg": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


class RemoteFastAPIProvider(BaseAIProvider):
    """Connects securely over HTTPS to a remote FastAPI LLM inference server."""

    provider_name = "server"
    supports_streaming = True

    def __init__(
        self,
        *,
        base_url: str | None = None,
        endpoint_path: str | None = None,
        health_path: str | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        timeout_seconds: int | None = None,
        consent_granted: bool | None = None,
        payload_encryption_key: str | None = None,
        allow_insecure_http: bool | None = None,
        max_payload_bytes: int | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (settings.REMOTE_LLM_BASE_URL if base_url is None else base_url).strip().rstrip("/")
        self.endpoint_path = (
            settings.REMOTE_LLM_ENDPOINT_PATH if endpoint_path is None else endpoint_path
        ).strip()
        self.health_path = (
            settings.REMOTE_LLM_HEALTH_PATH if health_path is None else health_path
        ).strip()
        self._api_key = (settings.REMOTE_LLM_API_KEY if api_key is None else api_key).strip()
        self.model_name = (model_name or settings.REMOTE_LLM_MODEL).strip()
        self.timeout_seconds = timeout_seconds or settings.REMOTE_LLM_TIMEOUT_SECONDS
        self.consent_granted = (
            settings.REMOTE_LLM_CONSENT_GRANTED if consent_granted is None else consent_granted
        )
        self._payload_encryption_key = (
            settings.REMOTE_LLM_PAYLOAD_ENCRYPTION_KEY
            if payload_encryption_key is None
            else payload_encryption_key
        ).strip()
        self.allow_insecure_http = (
            settings.REMOTE_LLM_ALLOW_INSECURE_HTTP
            if allow_insecure_http is None
            else allow_insecure_http
        )
        self.max_payload_bytes = max_payload_bytes or settings.INFERENCE_MAX_PAYLOAD_BYTES
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self._api_key)

    @property
    def is_key_configured(self) -> bool:
        return bool(self._api_key)

    def _validate_url(self) -> str | None:
        if not self.base_url:
            return "Remote inference server URL is not configured."
        parsed = urlparse(self.base_url)
        scheme = parsed.scheme.lower()
        if scheme not in ("https", "http") or not parsed.netloc:
            return "Remote inference server URL must be a valid HTTPS URL."
        if scheme != "https" and not self.allow_insecure_http:
            return "Remote inference server requires HTTPS (plaintext HTTP is blocked)."
        return None

    def _build_client(self, timeout: float) -> httpx.Client:
        if self._transport is not None:
            return httpx.Client(trust_env=False, timeout=timeout, transport=self._transport)
        return httpx.Client(trust_env=False, timeout=timeout)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }

    def _prepare_body(
        self,
        messages: list[ChatMessageInput],
        *,
        stream: bool,
        temperature: float,
        max_tokens: int,
    ) -> dict:
        raw_payload = {
            "model": self.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": stream,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        encoded_size = len(json.dumps(raw_payload).encode("utf-8"))
        if encoded_size > self.max_payload_bytes:
            raise AIProviderError(
                f"Request payload ({encoded_size} bytes) exceeds limit ({self.max_payload_bytes} bytes)."
            )
        if self._payload_encryption_key:
            return {
                "encrypted": True,
                "envelope": _encrypt_payload_aes_gcm(self._payload_encryption_key, raw_payload),
            }
        return raw_payload

    def _ensure_ready(self) -> None:
        if not self.consent_granted:
            raise AIProviderAuthError(
                "Remote server inference blocked: explicit user permission is not granted."
            )
        url_err = self._validate_url()
        if url_err:
            raise AIProviderError(url_err)
        if not self._api_key:
            raise AIProviderAuthError(
                "Remote server inference unavailable: REMOTE_LLM_API_KEY is not configured."
            )

    def health_check(self, *, verify_remote: bool = True) -> ProviderHealth:
        if not self.consent_granted:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="Remote server disabled: user permission not granted.",
            )
        url_err = self._validate_url()
        if url_err:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=url_err,
            )
        if not self._api_key:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="Remote server API key is not configured on backend.",
            )
        if not verify_remote:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=True,
                model_name=self.model_name,
                detail="Remote server configured and permitted.",
            )

        try:
            with self._build_client(5.0) as client:
                resp = client.get(
                    f"{self.base_url}{self.health_path}",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
                resp.raise_for_status()
            return ProviderHealth(
                provider_name=self.provider_name,
                available=True,
                model_name=self.model_name,
                detail="Remote FastAPI inference server reachable.",
            )
        except httpx.HTTPStatusError as exc:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=f"Remote server health rejected with HTTP {exc.response.status_code}.",
            )
        except Exception as exc:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=f"Remote server unreachable: {type(exc).__name__}",
            )

    def generate(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        self._ensure_ready()
        body = self._prepare_body(
            messages,
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        t0 = time.perf_counter()
        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                resp = client.post(
                    f"{self.base_url}{self.endpoint_path}",
                    json=body,
                    headers=self._headers(),
                )
                resp.raise_for_status()
                data = resp.json()
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                f"Remote server '{self.model_name}' timed out after {self.timeout_seconds}s."
            ) from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (401, 403):
                raise AIProviderAuthError(
                    f"Remote server authentication failed with HTTP {code}."
                ) from exc
            raise AIProviderError(
                f"Remote server request failed with HTTP {code}."
            ) from exc
        except Exception as exc:
            raise AIProviderError(
                f"Remote server generation failed: {type(exc).__name__}"
            ) from exc

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        # Support direct {answer/content} or OpenAI-like {choices:[{message:{content}}]} shapes
        content = str(data.get("answer") or data.get("content") or "").strip()
        if not content and data.get("choices"):
            msg = (data["choices"][0].get("message") or {}) if data["choices"] else {}
            content = str(msg.get("content") or "").strip()
        if not content:
            raise AIProviderError("Remote server returned an empty completion response.")

        usage = data.get("token_usage") or data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        tps = round(completion_tokens / (elapsed_ms / 1000.0), 2) if completion_tokens and elapsed_ms > 0 else 0.0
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
        self._ensure_ready()
        body = self._prepare_body(
            messages,
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        t0 = time.perf_counter()
        first_token_ms = 0
        emitted_any = False

        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                with client.stream(
                    "POST",
                    f"{self.base_url}{self.endpoint_path}",
                    json=body,
                    headers=self._headers(),
                ) as resp:
                    resp.raise_for_status()
                    for raw_line in resp.iter_lines():
                        if not raw_line or raw_line.startswith(":"):
                            continue
                        line = raw_line[5:].strip() if raw_line.startswith("data:") else raw_line.strip()
                        if not line:
                            continue
                        if line == "[DONE]":
                            elapsed_ms = int((time.perf_counter() - t0) * 1000)
                            yield StreamChunk(
                                text="",
                                done=True,
                                provider_name=self.provider_name,
                                model_name=self.model_name,
                                first_token_ms=first_token_ms or elapsed_ms,
                                latency_ms=elapsed_ms,
                                finish_reason="stop",
                            )
                            return

                        try:
                            event = json.loads(line)
                        except json.JSONDecodeError as exc:
                            raise AIProviderError("Remote server emitted malformed SSE JSON.") from exc

                        if event.get("error"):
                            raise AIProviderError(f"Remote server stream error: {event['error']}")

                        token_text = str(event.get("token") or event.get("text") or "")
                        if not token_text and event.get("choices"):
                            delta = (event["choices"][0].get("delta") or {}) if event["choices"] else {}
                            token_text = str(delta.get("content") or "")

                        if token_text and first_token_ms == 0:
                            first_token_ms = int((time.perf_counter() - t0) * 1000)
                        if token_text:
                            emitted_any = True

                        is_done = bool(event.get("done"))
                        if is_done:
                            elapsed_ms = int((time.perf_counter() - t0) * 1000)
                            usage = event.get("token_usage") or event.get("usage") or {}
                            prompt_tokens = int(usage.get("prompt_tokens") or 0)
                            completion_tokens = int(usage.get("completion_tokens") or 0)
                            total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
                            tps = (
                                round(completion_tokens / (elapsed_ms / 1000.0), 2)
                                if completion_tokens and elapsed_ms > 0
                                else 0.0
                            )
                            yield StreamChunk(
                                text=token_text,
                                done=True,
                                provider_name=self.provider_name,
                                model_name=str(event.get("model") or self.model_name),
                                token_usage={
                                    "prompt_tokens": prompt_tokens,
                                    "completion_tokens": completion_tokens,
                                    "total_tokens": total_tokens,
                                },
                                first_token_ms=first_token_ms or elapsed_ms,
                                latency_ms=elapsed_ms,
                                tokens_per_second=tps,
                                finish_reason=str(event.get("finish_reason") or "stop"),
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

            if not emitted_any:
                raise AIProviderError("Remote server stream closed without returning tokens.")
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            yield StreamChunk(
                text="",
                done=True,
                provider_name=self.provider_name,
                model_name=self.model_name,
                first_token_ms=first_token_ms or elapsed_ms,
                latency_ms=elapsed_ms,
                finish_reason="stop",
            )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                f"Remote server stream timed out after {self.timeout_seconds}s."
            ) from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (401, 403):
                raise AIProviderAuthError(
                    f"Remote server stream authentication failed with HTTP {code}."
                ) from exc
            raise AIProviderError(f"Remote server stream failed with HTTP {code}.") from exc
        except AIProviderError:
            raise
        except Exception as exc:
            raise AIProviderError(
                f"Remote server stream failed: {type(exc).__name__}"
            ) from exc
