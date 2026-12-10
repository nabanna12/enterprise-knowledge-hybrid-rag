"""OS-native secure credential storage backed by Windows Credential Manager (python-keyring)."""

from dataclasses import dataclass

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from app.core.exceptions import AppError

SERVICE_NAME = "EnterpriseKnowledgeAI"
_PROVIDER_ACCOUNTS = {
    "groq": "groq_api_key",
    "openai": "openai_api_key",
    "remote": "remote_llm_api_key",
}


class SecretStorageError(AppError):
    """Raised when secure OS credential storage is unavailable or fails."""

    status_code = 503
    code = "secret_storage_unavailable"


@dataclass(slots=True)
class SecretStorageStatus:
    """Non-secret diagnostic snapshot of OS credential store readiness."""

    available: bool
    backend_name: str
    detail: str


def _account_name(provider: str) -> str:
    key = provider.strip().lower()
    if key not in _PROVIDER_ACCOUNTS:
        raise ValueError(f"Unsupported secret storage provider '{provider}'.")
    return _PROVIDER_ACCOUNTS[key]


def _ensure_secure_backend() -> str:
    """Verify keyring points to a real OS vault rather than a fail/plaintext stub."""
    try:
        backend = keyring.get_keyring()
    except Exception as exc:
        raise SecretStorageError(
            "OS credential storage could not be initialized. Ensure Windows Credential Manager "
            "is available for this user session."
        ) from exc

    backend_cls = type(backend).__name__
    module_name = type(backend).__module__.lower()
    lowered = f"{module_name}.{backend_cls}".lower()

    if "fail" in lowered or "null" in lowered or "plaintext" in lowered:
        raise SecretStorageError(
            f"Secure OS credential backend unavailable (active backend: {backend_cls}). "
            "Verify Windows Credential Manager / pywin32-ctypes is functional; plaintext fallback is disabled."
        )
    return backend_cls


def get_secret_storage_status() -> SecretStorageStatus:
    """Return secure store availability without triggering plaintext fallbacks."""
    try:
        backend_name = _ensure_secure_backend()
        return SecretStorageStatus(
            available=True,
            backend_name=backend_name,
            detail=f"Windows Credential Manager active ({backend_name}).",
        )
    except SecretStorageError as exc:
        return SecretStorageStatus(
            available=False,
            backend_name="unavailable",
            detail=exc.message,
        )


def save_provider_api_key(provider: str, api_key: str) -> None:
    """Persist an API key strictly inside the OS Credential Manager."""
    cleaned = api_key.strip()
    if not cleaned:
        raise AppError("API key cannot be empty.")
    _ensure_secure_backend()
    account = _account_name(provider)
    try:
        keyring.set_password(SERVICE_NAME, account, cleaned)
    except (KeyringError, Exception) as exc:
        raise SecretStorageError(
            f"Failed to store {provider} API key in OS Credential Manager: {type(exc).__name__}."
        ) from exc


def get_provider_api_key(provider: str) -> str | None:
    """Retrieve a stored API key inside the backend process only (never return over API)."""
    _ensure_secure_backend()
    account = _account_name(provider)
    try:
        secret = keyring.get_password(SERVICE_NAME, account)
    except (KeyringError, Exception) as exc:
        raise SecretStorageError(
            f"Failed to read {provider} API key from OS Credential Manager: {type(exc).__name__}."
        ) from exc
    if secret is None:
        return None
    cleaned = secret.strip()
    return cleaned or None


def has_provider_api_key(provider: str) -> bool:
    """Return True when a non-empty key exists in OS Credential Manager without returning the value."""
    return bool(get_provider_api_key(provider))


def delete_provider_api_key(provider: str) -> bool:
    """Delete stored provider API key from OS Credential Manager. Returns True if removed."""
    _ensure_secure_backend()
    account = _account_name(provider)
    try:
        existing = keyring.get_password(SERVICE_NAME, account)
        if not existing:
            return False
        keyring.delete_password(SERVICE_NAME, account)
        return True
    except PasswordDeleteError:
        return False
    except (KeyringError, Exception) as exc:
        raise SecretStorageError(
            f"Failed to remove {provider} API key from OS Credential Manager: {type(exc).__name__}."
        ) from exc
