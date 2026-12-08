"""Unit tests for Phase 8 debounced event queue, Watchdog filtering, and path guards."""

from pathlib import Path
import time
import uuid

import pytest
from watchdog.events import (
    DirModifiedEvent,
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
)

from app.core.exceptions import UnauthorizedPathError
from app.monitoring.debouncer import DebouncedEventQueue, DebouncedFileEvent
from app.monitoring.watcher import AuthorizedSourceEventHandler
from app.services.file_scanner.scanner import inspect_authorized_file


def test_debounced_event_queue_coalesces_duplicate_bursts(tmp_path: Path) -> None:
    dispatched: list[DebouncedFileEvent] = []
    q = DebouncedEventQueue(debounce_seconds=0.15, dispatcher=dispatched.append)
    source_id = uuid.uuid4()
    target = tmp_path / "policy.txt"

    try:
        for _ in range(5):
            q.enqueue(source_id, target, "upsert")
        assert q.pending_count() == 1

        time.sleep(0.35)
        assert q.pending_count() == 0
        assert len(dispatched) == 1
        assert dispatched[0].action == "upsert"
        assert dispatched[0].file_path == str(target.resolve(strict=False))
    finally:
        q.shutdown()


def test_debounced_event_queue_delete_overrides_upsert_and_shutdown_cancels(
    tmp_path: Path,
) -> None:
    dispatched: list[DebouncedFileEvent] = []
    q = DebouncedEventQueue(debounce_seconds=0.15, dispatcher=dispatched.append)
    source_id = uuid.uuid4()
    target = tmp_path / "draft.md"

    q.enqueue(source_id, target, "upsert")
    q.enqueue(source_id, target, "delete")
    assert q.pending_count() == 1
    time.sleep(0.35)
    assert len(dispatched) == 1
    assert dispatched[0].action == "delete"

    # Shutdown cancels pending events cleanly
    q.enqueue(source_id, tmp_path / "cancelled.txt", "upsert")
    assert q.pending_count() == 1
    q.shutdown()
    assert q.pending_count() == 0
    time.sleep(0.25)
    assert len(dispatched) == 1


def test_authorized_source_event_handler_filters_and_handles_moves(tmp_path: Path) -> None:
    dispatched: list[DebouncedFileEvent] = []
    q = DebouncedEventQueue(debounce_seconds=0.0, dispatcher=dispatched.append)
    source_id = uuid.uuid4()
    root = tmp_path / "watched"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    handler = AuthorizedSourceEventHandler(source_id=source_id, root_path=root, queue=q)

    # Ignored events: directories, Office temp files, OS files, unsupported extensions, outside paths
    handler.on_modified(DirModifiedEvent(str(root)))
    handler.on_created(FileCreatedEvent(str(root / "~$lock.docx")))
    handler.on_created(FileCreatedEvent(str(root / "Thumbs.db")))
    handler.on_created(FileCreatedEvent(str(root / "installer.exe")))
    handler.on_created(FileCreatedEvent(str(outside / "secret.txt")))
    assert dispatched == []

    # Accepted events: create, modify, move, delete
    handler.on_created(FileCreatedEvent(str(root / "report.pdf")))
    handler.on_modified(FileModifiedEvent(str(root / "report.pdf")))
    handler.on_moved(FileMovedEvent(str(root / "report.pdf"), str(root / "final_report.pdf")))
    handler.on_deleted(FileDeletedEvent(str(root / "final_report.pdf")))

    assert [(Path(e.file_path).name, e.action) for e in dispatched] == [
        ("report.pdf", "upsert"),
        ("report.pdf", "upsert"),
        ("report.pdf", "delete"),
        ("final_report.pdf", "upsert"),
        ("final_report.pdf", "delete"),
    ]


def test_inspect_authorized_file_validates_paths_and_temp_files(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    valid = root / "guide.txt"
    valid.write_text("Hello world", encoding="utf-8")
    temp = root / "~$guide.docx"
    temp.write_text("lock", encoding="utf-8")
    exe = root / "app.exe"
    exe.write_bytes(b"MZ")

    status_ok, scanned, _ = inspect_authorized_file(valid, root)
    assert status_ok == "supported"
    assert scanned is not None and scanned.file_name == "guide.txt"

    assert inspect_authorized_file(temp, root)[0] == "ignored"
    assert inspect_authorized_file(exe, root)[0] == "unsupported"
    assert inspect_authorized_file(root / "missing.txt", root)[0] == "missing"

    with pytest.raises(UnauthorizedPathError):
        inspect_authorized_file(tmp_path / "outside.txt", root)
