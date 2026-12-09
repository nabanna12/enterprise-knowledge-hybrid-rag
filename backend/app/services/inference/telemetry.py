"""Non-sensitive operational telemetry recorder for dual-mode inference diagnostics."""

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import threading
from typing import Any


@dataclass(slots=True)
class TelemetryEvent:
    """Single non-sensitive operational event (contains ZERO prompt or document content)."""

    timestamp: str
    selected_mode: str
    provider_used: str
    model_name: str | None
    load_duration_ms: int
    retrieval_ms: int
    rerank_ms: int
    first_token_ms: int
    generation_ms: int
    token_count: int
    tokens_per_second: float
    fallback_used: bool
    timed_out: bool
    failed: bool


class InferenceTelemetryStore:
    """Thread-safe in-memory metrics store for diagnostics without storing sensitive payloads."""

    def __init__(self, *, history_limit: int = 50) -> None:
        self._history_limit = max(10, history_limit)
        self._events: deque[TelemetryEvent] = deque(maxlen=self._history_limit)
        self._total_requests = 0
        self._timeout_count = 0
        self._fallback_count = 0
        self._failure_count = 0
        self._lock = threading.Lock()

    def record(
        self,
        *,
        mode: str,
        provider: str,
        model: str | None,
        load_duration_ms: int = 0,
        retrieval_ms: int = 0,
        rerank_ms: int = 0,
        first_token_ms: int = 0,
        generation_ms: int = 0,
        token_count: int = 0,
        tokens_per_second: float = 0.0,
        fallback_used: bool = False,
        timed_out: bool = False,
        failed: bool = False,
    ) -> None:
        event = TelemetryEvent(
            timestamp=datetime.now(timezone.utc).isoformat(),
            selected_mode=mode,
            provider_used=provider,
            model_name=model,
            load_duration_ms=int(load_duration_ms),
            retrieval_ms=int(retrieval_ms),
            rerank_ms=int(rerank_ms),
            first_token_ms=int(first_token_ms),
            generation_ms=int(generation_ms),
            token_count=int(token_count),
            tokens_per_second=round(float(tokens_per_second), 2),
            fallback_used=bool(fallback_used),
            timed_out=bool(timed_out),
            failed=bool(failed),
        )
        with self._lock:
            self._total_requests += 1
            if timed_out:
                self._timeout_count += 1
            if fallback_used:
                self._fallback_count += 1
            if failed:
                self._failure_count += 1
            self._events.append(event)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()
            self._total_requests = 0
            self._timeout_count = 0
            self._fallback_count = 0
            self._failure_count = 0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            items = list(self._events)
            success_items = [e for e in items if not e.failed and e.provider_used != "none"]
            latest = items[-1] if items else None

            def _avg(values: list[float]) -> float:
                return round(sum(values) / len(values), 2) if values else 0.0

            return {
                "total_requests": self._total_requests,
                "timeout_count": self._timeout_count,
                "fallback_count": self._fallback_count,
                "failure_count": self._failure_count,
                "last_selected_mode": latest.selected_mode if latest else None,
                "last_provider_used": latest.provider_used if latest else None,
                "last_model_name": latest.model_name if latest else None,
                "averages": {
                    "load_duration_ms": _avg([e.load_duration_ms for e in success_items]),
                    "retrieval_ms": _avg([e.retrieval_ms for e in items]),
                    "rerank_ms": _avg([e.rerank_ms for e in items]),
                    "first_token_ms": _avg([e.first_token_ms for e in success_items]),
                    "generation_ms": _avg([e.generation_ms for e in success_items]),
                    "token_count": _avg([e.token_count for e in success_items]),
                    "tokens_per_second": _avg([e.tokens_per_second for e in success_items]),
                },
                "recent_events": [asdict(e) for e in list(reversed(items[-10:]))],
            }


_DEFAULT_TELEMETRY = InferenceTelemetryStore()


def get_default_telemetry() -> InferenceTelemetryStore:
    """Return process-wide non-sensitive telemetry aggregator."""
    return _DEFAULT_TELEMETRY
