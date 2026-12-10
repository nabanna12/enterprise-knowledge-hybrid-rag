"""Circuit breaker and short-lived request idempotency helpers for inference providers."""

from dataclasses import asdict, dataclass
import threading
import time
from typing import Any


@dataclass(slots=True)
class _CircuitEntry:
    consecutive_failures: int = 0
    opened_at: float | None = None
    last_failure_at: float | None = None
    last_error_time_epoch: float | None = None
    total_trips: int = 0


class ProviderCircuitBreaker:
    """Thread-safe per-provider circuit breaker with automatic half-open recovery."""

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        reset_seconds: int = 60,
    ) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.reset_seconds = max(1, reset_seconds)
        self._entries: dict[str, _CircuitEntry] = {}
        self._lock = threading.Lock()

    def is_open(self, provider_key: str) -> bool:
        """Return True while circuit is open and cooldown window has not elapsed."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(provider_key)
            if entry is None or entry.opened_at is None:
                return False
            if (now - entry.opened_at) >= self.reset_seconds:
                # Half-open: permit next probe attempt
                return False
            return True

    def record_success(self, provider_key: str) -> None:
        """Close the circuit and reset consecutive failure count after a successful call."""
        with self._lock:
            entry = self._entries.setdefault(provider_key, _CircuitEntry())
            entry.consecutive_failures = 0
            entry.opened_at = None

    def record_failure(self, provider_key: str) -> None:
        """Increment failure counter and trip circuit when threshold is reached."""
        now = time.monotonic()
        now_epoch = time.time()
        with self._lock:
            entry = self._entries.setdefault(provider_key, _CircuitEntry())
            entry.consecutive_failures += 1
            entry.last_failure_at = now
            entry.last_error_time_epoch = now_epoch
            if entry.consecutive_failures >= self.failure_threshold:
                if entry.opened_at is None:
                    entry.total_trips += 1
                entry.opened_at = now

    def reset(self, provider_key: str | None = None) -> None:
        with self._lock:
            if provider_key is None:
                self._entries.clear()
            else:
                self._entries.pop(provider_key, None)

    def get_status(self) -> dict[str, dict[str, Any]]:
        """Return non-sensitive circuit breaker status per provider."""
        now = time.monotonic()
        with self._lock:
            snapshot: dict[str, dict[str, Any]] = {}
            for key in ("local", "cloud", "server"):
                entry = self._entries.get(key)
                if entry is None:
                    snapshot[key] = {
                        "state": "closed",
                        "consecutive_failures": 0,
                        "cooldown_remaining_seconds": 0,
                        "total_trips": 0,
                    }
                    continue
                if entry.opened_at is not None:
                    elapsed = now - entry.opened_at
                    if elapsed < self.reset_seconds:
                        state = "open"
                        remaining = int(round(self.reset_seconds - elapsed))
                    else:
                        state = "half_open"
                        remaining = 0
                else:
                    state = "closed"
                    remaining = 0
                snapshot[key] = {
                    "state": state,
                    "consecutive_failures": entry.consecutive_failures,
                    "cooldown_remaining_seconds": remaining,
                    "total_trips": entry.total_trips,
                }
            return snapshot


class RequestIdempotencyStore:
    """Bounded in-memory idempotency store preventing duplicate single-shot execution."""

    def __init__(self, *, max_entries: int = 128, ttl_seconds: int = 300) -> None:
        self._max_entries = max(8, max_entries)
        self._ttl_seconds = max(10, ttl_seconds)
        self._items: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, request_id: str | None) -> Any | None:
        if not request_id:
            return None
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            item = self._items.get(request_id)
            if item is None:
                return None
            return item[1]

    def put(self, request_id: str | None, result: Any) -> None:
        if not request_id:
            return
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            if len(self._items) >= self._max_entries:
                oldest_key = next(iter(self._items))
                self._items.pop(oldest_key, None)
            self._items[request_id] = (now + self._ttl_seconds, result)

    def _prune(self, now: float) -> None:
        expired = [k for k, (exp, _v) in self._items.items() if exp <= now]
        for k in expired:
            self._items.pop(k, None)


_DEFAULT_CB: ProviderCircuitBreaker | None = None
_DEFAULT_IDEMPOTENCY = RequestIdempotencyStore()


def get_default_circuit_breaker() -> ProviderCircuitBreaker:
    global _DEFAULT_CB
    if _DEFAULT_CB is None:
        from app.config import get_settings

        settings = get_settings()
        _DEFAULT_CB = ProviderCircuitBreaker(
            failure_threshold=settings.LLM_CIRCUIT_BREAKER_THRESHOLD,
            reset_seconds=settings.LLM_CIRCUIT_BREAKER_RESET_SECONDS,
        )
    return _DEFAULT_CB


def get_default_idempotency_store() -> RequestIdempotencyStore:
    return _DEFAULT_IDEMPOTENCY
