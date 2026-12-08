"""Thread-safe event debouncer and duplicate suppression for filesystem events."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import threading
from typing import Literal
import uuid

EventAction = Literal["upsert", "delete"]


@dataclass(slots=True)
class DebouncedFileEvent:
    """Coalesced filesystem action ready for incremental indexing dispatch."""

    source_id: uuid.UUID
    file_path: str
    action: EventAction


class DebouncedEventQueue:
    """Coalesces rapid create/modify/delete bursts per `(source_id, normalized_path)`."""

    def __init__(
        self,
        *,
        debounce_seconds: float,
        dispatcher: Callable[[DebouncedFileEvent], None],
    ) -> None:
        if debounce_seconds < 0:
            raise ValueError("debounce_seconds must be non-negative.")
        self.debounce_seconds = debounce_seconds
        self._dispatcher = dispatcher
        self._lock = threading.Lock()
        self._dispatch_cond = threading.Condition(self._lock)
        self._active_dispatches = 0
        self._timers: dict[tuple[uuid.UUID, str], threading.Timer] = {}
        self._pending: dict[tuple[uuid.UUID, str], DebouncedFileEvent] = {}
        self._closed = False

    @staticmethod
    def _normalize_path(path: str | Path) -> str:
        return str(Path(path).resolve(strict=False))

    def enqueue(self, source_id: uuid.UUID, file_path: str | Path, action: EventAction) -> None:
        """Schedule or coalesce an event for `file_path` under `source_id`."""
        normalized = self._normalize_path(file_path)
        key = (source_id, normalized)

        if self.debounce_seconds == 0:
            self._dispatcher(DebouncedFileEvent(source_id=source_id, file_path=normalized, action=action))
            return

        with self._lock:
            if self._closed:
                return
            existing_timer = self._timers.pop(key, None)
            if existing_timer is not None:
                existing_timer.cancel()

            self._pending[key] = DebouncedFileEvent(
                source_id=source_id,
                file_path=normalized,
                action=action,
            )
            timer = threading.Timer(self.debounce_seconds, self._flush_key, args=(key,))
            timer.daemon = True
            self._timers[key] = timer
            timer.start()

    def _flush_key(self, key: tuple[uuid.UUID, str]) -> None:
        with self._lock:
            if self._closed:
                return
            self._timers.pop(key, None)
            event = self._pending.pop(key, None)
            if event is None:
                return
            self._active_dispatches += 1
        try:
            self._dispatcher(event)
        finally:
            with self._lock:
                self._active_dispatches -= 1
                self._dispatch_cond.notify_all()

    def pending_count(self) -> int:
        """Return the number of currently debounced pending file events."""
        with self._lock:
            return len(self._pending)

    def flush_all(self) -> int:
        """Immediately dispatch all pending events (canceling active timers)."""
        with self._lock:
            timers = list(self._timers.values())
            self._timers.clear()
            events = list(self._pending.values())
            self._pending.clear()
        for timer in timers:
            timer.cancel()
        for event in events:
            self._dispatcher(event)
        return len(events)

    def shutdown(self, wait_timeout: float = 10.0) -> None:
        """Cancel pending timers and wait briefly for any in-flight dispatch to finish."""
        with self._lock:
            self._closed = True
            timers = list(self._timers.values())
            self._timers.clear()
            self._pending.clear()
        for timer in timers:
            timer.cancel()
        with self._lock:
            self._dispatch_cond.wait_for(
                lambda: self._active_dispatches == 0,
                timeout=wait_timeout,
            )
