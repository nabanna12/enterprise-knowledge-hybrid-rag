"""Groq Cloud API provider (OpenAI-compatible HTTPS endpoints + SSE streaming + model discovery)."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
import hashlib
import json
import threading
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.core.provider_state import update_cloud_provider_state
from app.core.secrets import SecretStorageError, get_provider_api_key
from app.services.ai_providers.base import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderModelError,
    AIProviderTimeoutError,
    BaseAIProvider,
    ChatMessageInput,
    GenerationResult,
    ProviderHealth,
    StreamChunk,
)

RECOMMENDED_GROQ_MODEL = "openai/gpt-oss-20b"
RETIRED_GROQ_MODELS: frozenset[str] = frozenset(
    {
        "llama-3.1-8b-instant",
        "llama-3.3-70b-versatile",
    }
)
DEFAULT_MODEL_CACHE_TTL_SECONDS = 300.0
_NON_CHAT_MODEL_PREFIXES = ("whisper-",)
_NON_CHAT_MODEL_SUBSTRINGS = ("orpheus", "prompt-guard", "tts")

_MODEL_CACHE_LOCK = threading.Lock()
_MODEL_CACHE: dict[tuple[str, str, str], tuple[float, list["GroqModelInfo"]]] = {}


def clear_groq_model_cache() -> None:
    """Clear cached Groq /models inventories (intended for tests or manual resets)."""
    with _MODEL_CACHE_LOCK:
        _MODEL_CACHE.clear()


def is_retired_groq_model(model_id: str | None) -> bool:
    """Return True if model_id is a known retired Groq model."""
    return (model_id or "").strip().lower() in RETIRED_GROQ_MODELS


def is_chat_capable_groq_model(model_id: str | None) -> bool:
    """Return True if model_id is suitable for text chat completions."""
    normalized = (model_id or "").strip().lower()
    if not normalized or is_retired_groq_model(normalized):
        return False
    if any(normalized.startswith(prefix) for prefix in _NON_CHAT_MODEL_PREFIXES):
        return False
    if any(token in normalized for token in _NON_CHAT_MODEL_SUBSTRINGS):
        return False
    return True


def pick_recommended_groq_model(model_ids: list[str]) -> str | None:
    """Choose the recommended replacement only when confirmed in authenticated /models."""
    cleaned = [m.strip() for m in model_ids if isinstance(m, str) and m.strip()]
    if RECOMMENDED_GROQ_MODEL in cleaned:
        return RECOMMENDED_GROQ_MODEL
    for candidate in cleaned:
        if is_chat_capable_groq_model(candidate):
            return candidate
    return None


@dataclass(slots=True)
class GroqModelInfo:
    """Normalized metadata for an available Groq cloud model."""

    id: str
    owned_by: str | None = None
    context_window: int | None = None


@dataclass(slots=True)
class GroqConnectionTestResult:
    """Result of probing Groq /models with the configured API key."""

    ok: bool
    detail: str
    model_count: int = 0
    configured_model_available: bool = False
    models: list[GroqModelInfo] | None = None


def _compute_tps(tokens: int, latency_ms: int) -> float:
    if tokens <= 0 or latency_ms <= 0:
        return 0.0
    return round(tokens / (latency_ms / 1000.0), 2)


def _extract_error_message(resp: httpx.Response) -> str:
    """Extract safe non-secret API error detail from Groq error payload."""
    try:
        payload = resp.json()
        err = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(err, dict) and err.get("message"):
            msg = str(err["message"]).strip()
            # Guard against echoing keys in any external response
            if "gsk_" in msg.lower() or "bearer " in msg.lower():
                return f"Groq API returned HTTP {resp.status_code}."
            return msg[:240]
    except Exception:
        pass
    return f"HTTP {resp.status_code}"


class GroqProvider(BaseAIProvider):
    """Connects over HTTPS to Groq's OpenAI-compatible API when consented and configured."""

    provider_name = "groq"
    supports_streaming = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model_name: str | None = None,
        timeout_seconds: int | None = None,
        consent_granted: bool | None = None,
        enabled: bool | None = None,
        allow_insecure_http: bool = False,
        transport: httpx.BaseTransport | None = None,
        validate_model_before_chat: bool = False,
        known_available_models: list[str] | None = None,
        model_cache_ttl_seconds: float = DEFAULT_MODEL_CACHE_TTL_SECONDS,
        persist_state_on_refresh: bool = False,
        state_updater: Callable[..., Any] | None = None,
    ) -> None:
        settings = get_settings()
        self._explicit_api_key = api_key.strip() if api_key is not None else None
        self.base_url = (base_url or settings.GROQ_API_BASE_URL).strip().rstrip("/")
        self.model_name = (model_name or settings.GROQ_MODEL).strip()
        self.timeout_seconds = timeout_seconds or settings.GROQ_TIMEOUT_SECONDS
        self.consent_granted = bool(consent_granted) if consent_granted is not None else False
        self.enabled = settings.GROQ_ENABLED if enabled is None else bool(enabled)
        self._enforce_enabled = (enabled is not None) or validate_model_before_chat
        self.allow_insecure_http = allow_insecure_http
        self._transport = transport
        self.validate_model_before_chat = validate_model_before_chat
        self.known_available_models = (
            [m.strip() for m in known_available_models if isinstance(m, str) and m.strip()]
            if known_available_models
            else []
        )
        self.model_cache_ttl_seconds = max(0.0, float(model_cache_ttl_seconds))
        self.persist_state_on_refresh = persist_state_on_refresh
        self._state_updater = state_updater

    def _cache_key(self, api_key: str) -> tuple[str, str, str]:
        key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
        scope = f"transport:{id(self._transport)}" if self._transport is not None else "live"
        return (self.base_url, key_hash, scope)

    def invalidate_model_cache(self) -> None:
        """Remove any cached model list for this provider configuration."""
        api_key, err = self._resolve_api_key()
        if not api_key or err:
            return
        key = self._cache_key(api_key)
        with _MODEL_CACHE_LOCK:
            _MODEL_CACHE.pop(key, None)

    def _resolve_api_key(self) -> tuple[str | None, str | None]:
        """Return (api_key, storage_error_detail) without exposing secrets."""
        if self._explicit_api_key is not None:
            return (self._explicit_api_key or None), None
        try:
            return get_provider_api_key("groq"), None
        except SecretStorageError as exc:
            return None, exc.message

    @property
    def is_key_configured(self) -> bool:
        key, err = self._resolve_api_key()
        return bool(key and not err)

    def _validate_base_url(self) -> str | None:
        if not self.base_url:
            return "Groq API base URL is not configured."
        parsed = urlparse(self.base_url)
        scheme = parsed.scheme.lower()
        if scheme not in ("https", "http") or not parsed.netloc:
            return "Groq API base URL must be a valid HTTPS URL (for example https://api.groq.com/openai/v1)."
        if scheme != "https" and not self.allow_insecure_http:
            return "Groq API base URL must use HTTPS."
        return None

    def _build_client(self, timeout: float) -> httpx.Client:
        if self._transport is not None:
            return httpx.Client(trust_env=False, timeout=timeout, transport=self._transport)
        return httpx.Client(trust_env=False, timeout=timeout)

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def list_models(self, *, use_cache: bool = False) -> list[GroqModelInfo]:
        """Query GET /models on Groq (with optional short-lived TTL cache)."""
        url_err = self._validate_base_url()
        if url_err:
            raise AIProviderError(url_err)

        api_key, storage_err = self._resolve_api_key()
        if storage_err:
            raise AIProviderError(storage_err)
        if not api_key:
            raise AIProviderAuthError("Groq API key is not configured in Windows Credential Manager.")

        cache_key = self._cache_key(api_key)
        if use_cache and self.model_cache_ttl_seconds > 0:
            with _MODEL_CACHE_LOCK:
                cached = _MODEL_CACHE.get(cache_key)
                if cached is not None:
                    fetched_at, cached_models = cached
                    if (time.monotonic() - fetched_at) < self.model_cache_ttl_seconds:
                        return list(cached_models)

        try:
            with self._build_client(min(float(self.timeout_seconds), 15.0)) as client:
                resp = client.get(
                    f"{self.base_url}/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError("Groq /models request timed out.") from exc
        except httpx.RequestError as exc:
            raise AIProviderError(
                f"Unable to reach Groq API ({type(exc).__name__}). Check network/DNS connectivity."
            ) from exc

        if resp.status_code == 401:
            raise AIProviderAuthError(
                "Groq rejected the API key (HTTP 401: invalid, expired, or revoked key)."
            )
        if resp.status_code == 403:
            raise AIProviderAuthError(
                "Groq denied access (HTTP 403: insufficient API key permissions)."
            )
        if resp.status_code == 429:
            raise AIProviderError(
                "Groq API rate limit reached (HTTP 429). Wait briefly or inspect free-tier limits."
            )
        if resp.status_code >= 500:
            raise AIProviderError(
                f"Groq service returned HTTP {resp.status_code}. Please retry shortly."
            )
        if not resp.is_success:
            raise AIProviderError(f"Groq model listing failed: {_extract_error_message(resp)}")

        try:
            data = resp.json()
        except Exception as exc:
            raise AIProviderError("Groq /models returned malformed JSON.") from exc

        raw_items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw_items, list):
            raise AIProviderError("Groq /models response did not contain a model list.")

        models: list[GroqModelInfo] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            if not model_id:
                continue
            ctx = item.get("context_window")
            models.append(
                GroqModelInfo(
                    id=model_id,
                    owned_by=str(item["owned_by"]) if item.get("owned_by") else None,
                    context_window=int(ctx) if isinstance(ctx, int) else None,
                )
            )
        models.sort(key=lambda m: m.id.lower())

        with _MODEL_CACHE_LOCK:
            _MODEL_CACHE[cache_key] = (time.monotonic(), list(models))

        if self.persist_state_on_refresh:
            updater = self._state_updater or update_cloud_provider_state
            try:
                updater(last_fetched_models=[m.id for m in models])
            except Exception:
                pass

        return models

    def test_connection(self) -> GroqConnectionTestResult:
        """Verify API key validity and model availability without sending any user prompts."""
        try:
            models = self.list_models(use_cache=False)
        except (AIProviderAuthError, AIProviderTimeoutError, AIProviderError) as exc:
            return GroqConnectionTestResult(ok=False, detail=str(exc))

        ids = [m.id for m in models]
        retired = is_retired_groq_model(self.model_name)
        model_ok = (not retired) and (self.model_name in ids)
        rec = pick_recommended_groq_model(ids)
        if retired and rec:
            status_note = f"retired; recommended replacement '{rec}' is available"
        elif retired:
            status_note = "retired and unavailable"
        elif model_ok:
            status_note = "verified"
        else:
            status_note = "not listed in response"
        detail = (
            f"Connected to Groq ({len(models)} models available; selected '{self.model_name}' "
            f"{status_note})."
        )
        return GroqConnectionTestResult(
            ok=True,
            detail=detail,
            model_count=len(models),
            configured_model_available=model_ok,
            models=models,
        )

    def health_check(self, *, verify_remote: bool = False) -> ProviderHealth:
        url_err = self._validate_base_url()
        if url_err:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=url_err,
            )

        api_key, storage_err = self._resolve_api_key()
        if storage_err:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=storage_err,
            )
        if not api_key:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="Groq API key is not configured.",
            )
        if not self.consent_granted:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="Groq Cloud AI disabled: explicit user cloud consent has not been granted.",
            )
        if self._enforce_enabled and not self.enabled:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail="Groq Cloud AI provider is disabled in Settings.",
            )
        if not verify_remote:
            if is_retired_groq_model(self.model_name):
                return ProviderHealth(
                    provider_name=self.provider_name,
                    available=False,
                    model_name=self.model_name,
                    detail=self._build_model_unavailable_message(
                        available_ids=self.known_available_models,
                        retired=True,
                    ),
                )
            if self.known_available_models and self.model_name not in self.known_available_models:
                return ProviderHealth(
                    provider_name=self.provider_name,
                    available=False,
                    model_name=self.model_name,
                    detail=self._build_model_unavailable_message(
                        available_ids=self.known_available_models,
                        retired=False,
                    ),
                )
            return ProviderHealth(
                provider_name=self.provider_name,
                available=True,
                model_name=self.model_name,
                detail="Groq API key configured securely and cloud consent granted.",
            )

        try:
            models = self.validate_configured_model(force_refresh=False)
        except (AIProviderModelError, AIProviderAuthError, AIProviderTimeoutError, AIProviderError) as exc:
            return ProviderHealth(
                provider_name=self.provider_name,
                available=False,
                model_name=self.model_name,
                detail=str(exc),
            )
        return ProviderHealth(
            provider_name=self.provider_name,
            available=True,
            model_name=self.model_name,
            detail=f"Groq model '{self.model_name}' verified against {len(models)} available models.",
        )

    def _build_model_unavailable_message(
        self,
        *,
        available_ids: list[str],
        retired: bool,
        detail: str | None = None,
    ) -> str:
        rec = pick_recommended_groq_model(available_ids)
        chat_candidates = [m for m in available_ids if is_chat_capable_groq_model(m)]
        sample = ", ".join(chat_candidates[:5] or available_ids[:5])
        if retired:
            hint = (
                f"Recommended replacement '{rec}' is available in your Groq account. "
                if rec
                else (
                    f"Available models for your key: {sample}. "
                    if sample
                    else "Fetch available models in Settings -> Cloud AI. "
                )
            )
            return (
                f"Groq model '{self.model_name}' has been retired and is no longer accessible. "
                f"{hint}Open Settings -> Cloud AI -> Groq Model to select and save an active model."
            )
        suffix = f" ({detail})" if detail else ""
        if sample:
            return (
                f"Groq model '{self.model_name}' is not accessible for your API key{suffix}. "
                f"Available models include: {sample}. Select an available model in Settings -> Cloud AI."
            )
        return (
            f"Groq model '{self.model_name}' is not accessible for your API key{suffix}. "
            "Open Settings -> Cloud AI -> Fetch Available Models to select a supported model."
        )

    def _ensure_inference_allowed(self) -> str:
        url_err = self._validate_base_url()
        if url_err:
            raise AIProviderError(url_err)
        if not self.consent_granted:
            raise AIProviderAuthError(
                "Groq cloud inference blocked: explicit user cloud consent is disabled in Settings."
            )
        if self._enforce_enabled and not self.enabled:
            raise AIProviderAuthError(
                "Groq Cloud AI provider is disabled in Settings."
            )
        api_key, storage_err = self._resolve_api_key()
        if storage_err:
            raise AIProviderAuthError(storage_err)
        if not api_key:
            raise AIProviderAuthError(
                "Groq cloud inference unavailable: no API key saved in Windows Credential Manager."
            )
        if not self.model_name:
            raise AIProviderModelError("Groq model name is not configured.")
        return api_key

    def validate_configured_model(self, *, force_refresh: bool = False) -> list[GroqModelInfo]:
        """Confirm API key, consent, enabled flag, and configured model against authenticated /models."""
        self._ensure_inference_allowed()
        retired = is_retired_groq_model(self.model_name)
        try:
            models = self.list_models(use_cache=not force_refresh)
        except AIProviderAuthError:
            raise
        except AIProviderError as exc:
            if retired:
                raise AIProviderModelError(
                    self._build_model_unavailable_message(available_ids=[], retired=True),
                    model_name=self.model_name,
                    available_models=[],
                    retired=True,
                ) from exc
            raise

        available_ids = [m.id for m in models]
        if retired or self.model_name not in available_ids:
            raise AIProviderModelError(
                self._build_model_unavailable_message(
                    available_ids=available_ids,
                    retired=retired,
                ),
                model_name=self.model_name,
                available_models=available_ids,
                retired=retired,
            )
        return models

    def _is_model_error_response(self, resp: httpx.Response, detail: str) -> bool:
        if resp.status_code == 404:
            return True
        lowered = detail.lower()
        err_code = ""
        try:
            payload = resp.json()
            err = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(err, dict):
                err_code = str(err.get("code") or "").lower()
        except Exception:
            pass
        if err_code in ("model_not_found", "model_decommissioned"):
            return True
        if is_retired_groq_model(self.model_name):
            return True
        return any(
            marker in lowered
            for marker in (
                "does not exist",
                "do not have access",
                "model_not_found",
                "model not found",
                "decommissioned",
                "deprecated",
                "retired",
            )
        )

    def _build_chat_payload(
        self,
        messages: list[ChatMessageInput],
        *,
        stream: bool,
        temperature: float,
        max_tokens: int,
    ) -> dict[str, Any]:
        # Standard OpenAI-compatible JSON payload supported by Groq (never send AES-GCM envelope or logprobs)
        return {
            "model": self.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": max(float(temperature), 1e-8),
            "max_tokens": int(max_tokens),
            "stream": stream,
        }

    def _map_status_error(self, resp: httpx.Response) -> AIProviderError:
        detail = _extract_error_message(resp)
        if resp.status_code == 401:
            return AIProviderAuthError(
                "Groq rejected the request (HTTP 401: invalid, expired, or revoked API key)."
            )
        if resp.status_code == 403:
            return AIProviderAuthError(
                "Groq denied access (HTTP 403: insufficient API key permissions)."
            )
        if resp.status_code == 429:
            return AIProviderError(
                f"Groq free-tier rate limit reached (HTTP 429): {detail}"
            )
        if resp.status_code in (400, 404):
            if self._is_model_error_response(resp, detail):
                self.invalidate_model_cache()
                refreshed_ids: list[str] = []
                try:
                    refreshed_ids = [m.id for m in self.list_models(use_cache=False)]
                except AIProviderAuthError:
                    raise
                except AIProviderError:
                    pass
                retired = is_retired_groq_model(self.model_name)
                return AIProviderModelError(
                    self._build_model_unavailable_message(
                        available_ids=refreshed_ids,
                        retired=retired,
                        detail=detail,
                    ),
                    model_name=self.model_name,
                    available_models=refreshed_ids,
                    retired=retired,
                )
            return AIProviderError(
                f"Groq rejected request for '{self.model_name}' (HTTP {resp.status_code}): {detail}"
            )
        if resp.status_code >= 500:
            return AIProviderError(
                f"Groq server error (HTTP {resp.status_code}): {detail}"
            )
        return AIProviderError(f"Groq request failed ({detail}).")

    def generate(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> GenerationResult:
        api_key = self._ensure_inference_allowed()
        if self.validate_model_before_chat:
            self.validate_configured_model()
        payload = self._build_chat_payload(
            messages,
            stream=False,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        t0 = time.perf_counter()
        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=self._headers(api_key),
                )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                f"Groq model '{self.model_name}' timed out after {self.timeout_seconds}s."
            ) from exc
        except httpx.RequestError as exc:
            raise AIProviderError(
                f"Groq network error for '{self.model_name}': {type(exc).__name__}."
            ) from exc

        if not resp.is_success:
            raise self._map_status_error(resp)

        try:
            data = resp.json()
        except Exception as exc:
            raise AIProviderError("Groq returned invalid JSON payload.") from exc

        elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
        choices = data.get("choices") or []
        first_msg = (choices[0].get("message") if choices and isinstance(choices[0], dict) else None) or {}
        content = str(first_msg.get("content") or "").strip()
        if not content:
            raise AIProviderError("Groq returned an empty completion response.")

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
            first_token_ms=elapsed_ms,
            tokens_per_second=_compute_tps(completion_tokens, elapsed_ms),
        )

    def generate_stream(
        self,
        messages: list[ChatMessageInput],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> Iterator[StreamChunk]:
        api_key = self._ensure_inference_allowed()
        if self.validate_model_before_chat:
            self.validate_configured_model()
        payload = self._build_chat_payload(
            messages,
            stream=True,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        t0 = time.perf_counter()
        first_token_ms = 0
        final_usage: dict[str, int] = {}
        finish_reason: str | None = None
        seen_content = False

        try:
            with self._build_client(float(self.timeout_seconds)) as client:
                with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                ) as resp:
                    if not resp.is_success:
                        resp.read()
                        raise self._map_status_error(resp)

                    for raw_line in resp.iter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":") or not line.startswith("data:"):
                            continue
                        raw_data = line[5:].strip()
                        if raw_data == "[DONE]":
                            total_ms = int(round((time.perf_counter() - t0) * 1000))
                            completion_tokens = int(final_usage.get("completion_tokens") or 0)
                            yield StreamChunk(
                                text="",
                                done=True,
                                provider_name=self.provider_name,
                                model_name=self.model_name,
                                token_usage=final_usage,
                                first_token_ms=first_token_ms or total_ms,
                                latency_ms=total_ms,
                                tokens_per_second=_compute_tps(completion_tokens, total_ms),
                                finish_reason=finish_reason or "stop",
                            )
                            return

                        try:
                            event_obj = json.loads(raw_data)
                        except json.JSONDecodeError as exc:
                            raise AIProviderError("Groq returned a malformed SSE JSON event.") from exc

                        if not isinstance(event_obj, dict):
                            raise AIProviderError("Groq returned an unexpected SSE event structure.")

                        if "error" in event_obj and event_obj["error"]:
                            raise AIProviderError(
                                str(event_obj["error"].get("message") or "Groq stream error.")
                            )

                        # OpenAI-compatible usage or Groq x_groq.usage field
                        usage_obj = event_obj.get("usage") or (
                            (event_obj.get("x_groq") or {}).get("usage")
                            if isinstance(event_obj.get("x_groq"), dict)
                            else None
                        )
                        if isinstance(usage_obj, dict) and usage_obj:
                            p_tok = int(usage_obj.get("prompt_tokens") or 0)
                            c_tok = int(usage_obj.get("completion_tokens") or 0)
                            t_tok = int(usage_obj.get("total_tokens") or (p_tok + c_tok))
                            final_usage = {
                                "prompt_tokens": p_tok,
                                "completion_tokens": c_tok,
                                "total_tokens": t_tok,
                            }

                        choices = event_obj.get("choices") or []
                        if choices and isinstance(choices[0], dict):
                            choice0 = choices[0]
                            delta = choice0.get("delta") or {}
                            text_piece = str(delta.get("content") or "")
                            if choice0.get("finish_reason"):
                                finish_reason = str(choice0["finish_reason"])
                            if text_piece:
                                seen_content = True
                                if first_token_ms == 0:
                                    first_token_ms = int(round((time.perf_counter() - t0) * 1000))
                                yield StreamChunk(
                                    text=text_piece,
                                    done=False,
                                    provider_name=self.provider_name,
                                    model_name=str(event_obj.get("model") or self.model_name),
                                )
        except httpx.TimeoutException as exc:
            raise AIProviderTimeoutError(
                f"Groq stream timed out after {self.timeout_seconds}s."
            ) from exc
        except httpx.RequestError as exc:
            raise AIProviderError(
                f"Groq stream connection error: {type(exc).__name__}."
            ) from exc

        if not seen_content:
            raise AIProviderError("Groq stream closed without returning any tokens.")
        total_ms = int(round((time.perf_counter() - t0) * 1000))
        completion_tokens = int(final_usage.get("completion_tokens") or 0)
        yield StreamChunk(
            text="",
            done=True,
            provider_name=self.provider_name,
            model_name=self.model_name,
            token_usage=final_usage,
            first_token_ms=first_token_ms or total_ms,
            latency_ms=total_ms,
            tokens_per_second=_compute_tps(completion_tokens, total_ms),
            finish_reason=finish_reason or "stop",
        )
