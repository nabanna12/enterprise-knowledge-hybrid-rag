"""Non-secret persisted runtime preferences for cloud providers (never stores API keys or tokens)."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import threading
from typing import Any

from app.config import BACKEND_DIR, get_settings

DEFAULT_STATE_FILE = BACKEND_DIR / "data" / "cloud_provider_state.json"
_LOCK = threading.Lock()


@dataclass(slots=True)
class CloudProviderRuntimeState:
    """Non-secret runtime settings and last connection test summary for cloud providers."""

    cloud_provider: str = "groq"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_enabled: bool = False
    last_test_ok: bool | None = None
    last_test_detail: str | None = None
    last_test_at: str | None = None
    last_fetched_models: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_cloud_provider_state(state_file: Path | None = None) -> CloudProviderRuntimeState:
    """Load persisted non-secret cloud preferences merged with config defaults."""
    settings = get_settings()
    path = state_file or DEFAULT_STATE_FILE
    base = CloudProviderRuntimeState(
        cloud_provider=settings.CLOUD_PROVIDER,
        groq_base_url=settings.GROQ_API_BASE_URL,
        groq_enabled=settings.GROQ_ENABLED,
    )
    with _LOCK:
        if not path.is_file():
            return base
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return base
        if not isinstance(raw, dict):
            return base
        if isinstance(raw.get("cloud_provider"), str) and raw["cloud_provider"] in ("groq", "remote", "openai"):
            base.cloud_provider = raw["cloud_provider"]
        if isinstance(raw.get("groq_base_url"), str) and raw["groq_base_url"].strip():
            base.groq_base_url = raw["groq_base_url"].strip().rstrip("/")
        if isinstance(raw.get("groq_enabled"), bool):
            base.groq_enabled = raw["groq_enabled"]
        if raw.get("last_test_ok") is None or isinstance(raw.get("last_test_ok"), bool):
            base.last_test_ok = raw.get("last_test_ok")
        if isinstance(raw.get("last_test_detail"), str):
            base.last_test_detail = raw["last_test_detail"]
        if isinstance(raw.get("last_test_at"), str):
            base.last_test_at = raw["last_test_at"]
        if isinstance(raw.get("last_fetched_models"), list):
            base.last_fetched_models = [str(m) for m in raw["last_fetched_models"] if isinstance(m, str)]
        return base


def update_cloud_provider_state(
    *,
    state_file: Path | None = None,
    **updates: Any,
) -> CloudProviderRuntimeState:
    """Atomically update and persist non-secret cloud provider metadata."""
    path = state_file or DEFAULT_STATE_FILE
    current = load_cloud_provider_state(path)
    for key, val in updates.items():
        if hasattr(current, key):
            setattr(current, key, val)
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(current.to_dict(), indent=2), encoding="utf-8")
        tmp_path.replace(path)
    return current
