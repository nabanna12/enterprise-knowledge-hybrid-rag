"""Authorized local folder scanner with SHA-256 hashing and path safety."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import mimetypes
import os
from pathlib import Path

from app.core.security import resolve_authorized_path

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".docx",
        ".txt",
        ".md",
        ".csv",
        ".xlsx",
        ".pptx",
        ".png",
        ".jpg",
        ".jpeg",
        ".tiff",
        ".tif",
        ".bmp",
        ".webp",
    }
)

IGNORED_FILENAMES: frozenset[str] = frozenset({"thumbs.db", "desktop.ini", ".ds_store"})


@dataclass(slots=True)
class ScannedFile:
    """Metadata for a discovered supported file inside an authorized folder."""

    file_path: Path
    file_name: str
    extension: str
    mime_type: str | None
    size_bytes: int
    sha256_hash: str
    modified_at: datetime


@dataclass(slots=True)
class ScanResult:
    """Result of scanning a single authorized knowledge source directory."""

    root_path: Path
    supported_files: list[ScannedFile] = field(default_factory=list)
    skipped_unsupported: list[str] = field(default_factory=list)
    skipped_oversized: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hash of a file read-only in bounded memory chunks."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def is_ignored_temp_file(name: str) -> bool:
    """Skip OS metadata files and Microsoft Office temporary lock files."""
    lower = name.lower()
    return lower in IGNORED_FILENAMES or lower.startswith("~$")


def scan_authorized_folder(
    folder_path: str | Path,
    max_file_size_mb: int = 100,
) -> ScanResult:
    """Walk an authorized folder safely without following escaping symlinks or modifying files."""
    root = resolve_authorized_path(folder_path, [folder_path])
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Authorized folder does not exist or is not a directory: {root}")

    max_bytes = max_file_size_mb * 1024 * 1024
    result = ScanResult(root_path=root)

    for dirpath, _, filenames in os.walk(root, followlinks=False):
        for filename in sorted(filenames):
            if is_ignored_temp_file(filename):
                continue

            raw_candidate = Path(dirpath) / filename
            try:
                resolved_file = resolve_authorized_path(raw_candidate, [root])
                if not resolved_file.is_file():
                    continue
            except Exception as exc:
                result.errors.append(f"{raw_candidate}: {exc}")
                continue

            ext = resolved_file.suffix.lower()
            if ext not in SUPPORTED_EXTENSIONS:
                result.skipped_unsupported.append(str(resolved_file))
                continue

            try:
                stat = resolved_file.stat()
                if stat.st_size > max_bytes:
                    result.skipped_oversized.append(str(resolved_file))
                    continue

                sha256 = compute_sha256(resolved_file)
                mime_type, _ = mimetypes.guess_type(str(resolved_file))
                modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)

                result.supported_files.append(
                    ScannedFile(
                        file_path=resolved_file,
                        file_name=resolved_file.name,
                        extension=ext,
                        mime_type=mime_type,
                        size_bytes=stat.st_size,
                        sha256_hash=sha256,
                        modified_at=modified_at,
                    )
                )
            except OSError as exc:
                result.errors.append(f"{resolved_file}: {exc}")

    return result
