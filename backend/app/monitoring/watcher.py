"""Watchdog real-time file monitor for authorized local knowledge folders."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from pathlib import Path
import threading
from typing import Literal
import uuid

from sqlalchemy.orm import Session
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.config import get_settings
from app.core.security import resolve_authorized_path
from app.database import SessionLocal
from app.repositories.knowledge import KnowledgeSourceRepository
from app.services.file_scanner.scanner import SUPPORTED_EXTENSIONS, is_ignored_temp_file
from app.services.orchestration.ingestion import remove_authorized_file, sync_authorized_file
from app.monitoring.debouncer import DebouncedEventQueue, DebouncedFileEvent

logger = logging.getLogger(__name__)

DispatchMode = Literal["celery", "inline"]


@dataclass(slots=True)
class WatchedSourceInfo:
    """Metadata describing an actively watched knowledge source folder."""

    source_id: uuid.UUID
    name: str
    folder_path: str


class AuthorizedSourceEventHandler(FileSystemEventHandler):
    """Watchdog handler forwarding authorized file events to a debounced queue."""

    def __init__(
        self,
        *,
        source_id: uuid.UUID,
        root_path: Path,
        queue: DebouncedEventQueue,
    ) -> None:
        super().__init__()
        self.source_id = source_id
        self.root_path = root_path
        self.queue = queue

    def _is_eligible_path(self, raw_path: str) -> bool:
        candidate = Path(raw_path)
        if is_ignored_temp_file(candidate.name):
            return False
        if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return False
        try:
            resolve_authorized_path(candidate, [self.root_path])
            return True
        except Exception:
            return False

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._is_eligible_path(event.src_path):
            self.queue.enqueue(self.source_id, event.src_path, "upsert")

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._is_eligible_path(event.src_path):
            self.queue.enqueue(self.source_id, event.src_path, "upsert")

    def on_deleted(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._is_eligible_path(event.src_path):
            self.queue.enqueue(self.source_id, event.src_path, "delete")

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        if self._is_eligible_path(event.src_path):
            self.queue.enqueue(self.source_id, event.src_path, "delete")
        dest_path = getattr(event, "dest_path", None)
        if dest_path and self._is_eligible_path(dest_path):
            self.queue.enqueue(self.source_id, dest_path, "upsert")


class FolderWatcherManager:
    """Lifecycle manager for Watchdog observers over authorized knowledge sources."""

    def __init__(
        self,
        *,
        debounce_seconds: float | None = None,
        dispatch_mode: DispatchMode = "celery",
        dispatcher: Callable[[DebouncedFileEvent], None] | None = None,
    ) -> None:
        settings = get_settings()
        self.debounce_seconds = (
            settings.WATCHDOG_DEBOUNCE_SECONDS if debounce_seconds is None else debounce_seconds
        )
        self.dispatch_mode = dispatch_mode
        self._custom_dispatcher = dispatcher
        self._lock = threading.Lock()
        self._observer: Observer | None = None
        self._queue: DebouncedEventQueue | None = None
        self._watches: dict[uuid.UUID, tuple[object, WatchedSourceInfo]] = {}
        self._events_dispatched = 0
        self._last_event_at: datetime | None = None

    def _default_dispatch(self, event: DebouncedFileEvent) -> None:
        with self._lock:
            self._events_dispatched += 1
            self._last_event_at = datetime.now(timezone.utc)

        if self._custom_dispatcher is not None:
            self._custom_dispatcher(event)
            return

        if self.dispatch_mode == "celery":
            from app.workers.tasks import remove_authorized_file_task, sync_authorized_file_task

            if event.action == "delete":
                remove_authorized_file_task.delay(str(event.source_id), event.file_path)
            else:
                sync_authorized_file_task.delay(str(event.source_id), event.file_path, False)
            return

        with SessionLocal() as db:
            if event.action == "delete":
                remove_authorized_file(db, event.source_id, event.file_path)
            else:
                sync_authorized_file(db, event.source_id, event.file_path)

    def start(self, db: Session | None = None) -> dict:
        """Start the Watchdog observer and schedule watches for active auto-sync sources."""
        with self._lock:
            if self._observer is not None and self._observer.is_alive():
                pass
            else:
                self._queue = DebouncedEventQueue(
                    debounce_seconds=self.debounce_seconds,
                    dispatcher=self._default_dispatch,
                )
                observer = Observer()
                observer.start()
                self._observer = observer
        self.refresh_watches(db)
        return self.status()

    def stop(self) -> dict:
        """Stop the Watchdog observer and cancel pending debounced timers."""
        with self._lock:
            observer = self._observer
            queue = self._queue
            self._observer = None
            self._queue = None
            self._watches.clear()

        if queue is not None:
            queue.shutdown()
        if observer is not None:
            observer.stop()
            observer.join(timeout=5.0)
        return self.status()

    def refresh_watches(self, db: Session | None = None) -> dict:
        """Synchronize scheduled Watchdog directories with KnowledgeSource rows in DB."""
        own_session = db is None
        session = db or SessionLocal()
        try:
            sources = KnowledgeSourceRepository(session).list_all()
            desired: dict[uuid.UUID, WatchedSourceInfo] = {}
            for src in sources:
                if not src.is_enabled or src.is_paused or not src.auto_sync:
                    continue
                folder = Path(src.folder_path)
                if folder.exists() and folder.is_dir():
                    desired[src.id] = WatchedSourceInfo(
                        source_id=src.id,
                        name=src.name,
                        folder_path=str(folder),
                    )
        finally:
            if own_session:
                session.close()

        with self._lock:
            if self._observer is None or not self._observer.is_alive() or self._queue is None:
                return self._status_locked()

            # Unschedule removed/paused/disabled sources or changed paths
            for source_id in list(self._watches.keys()):
                watch_handle, current_info = self._watches[source_id]
                desired_info = desired.get(source_id)
                if desired_info is None or desired_info.folder_path != current_info.folder_path:
                    try:
                        self._observer.unschedule(watch_handle)
                    except Exception:
                        logger.debug("Unschedule failed for source_id=%s", source_id, exc_info=True)
                    self._watches.pop(source_id, None)

            # Schedule newly active sources
            for source_id, info in desired.items():
                if source_id in self._watches:
                    continue
                handler = AuthorizedSourceEventHandler(
                    source_id=info.source_id,
                    root_path=Path(info.folder_path),
                    queue=self._queue,
                )
                handle = self._observer.schedule(handler, info.folder_path, recursive=True)
                self._watches[source_id] = (handle, info)

            return self._status_locked()

    def _status_locked(self) -> dict:
        running = self._observer is not None and self._observer.is_alive()
        pending = self._queue.pending_count() if self._queue is not None else 0
        watched_sources = [
            {
                "source_id": str(info.source_id),
                "name": info.name,
                "folder_path": info.folder_path,
            }
            for _, info in self._watches.values()
        ]
        return {
            "running": running,
            "dispatch_mode": self.dispatch_mode,
            "debounce_seconds": self.debounce_seconds,
            "watched_count": len(watched_sources),
            "watched_sources": watched_sources,
            "pending_events": pending,
            "events_dispatched": self._events_dispatched,
            "last_event_at": self._last_event_at,
        }

    def status(self) -> dict:
        """Return live status of the file monitor and watched folders."""
        with self._lock:
            return self._status_locked()


_watcher_manager: FolderWatcherManager | None = None
_watcher_lock = threading.Lock()


def get_watcher_manager() -> FolderWatcherManager:
    """Return the singleton FolderWatcherManager instance."""
    global _watcher_manager
    if _watcher_manager is None:
        with _watcher_lock:
            if _watcher_manager is None:
                _watcher_manager = FolderWatcherManager()
    return _watcher_manager
