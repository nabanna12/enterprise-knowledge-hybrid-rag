"""Local API authentication, path traversal protection, and prompt isolation helpers."""

import hmac
import re
from collections.abc import Iterable
from pathlib import Path

from fastapi import Header

from app.config import get_settings
from app.core.exceptions import AuthenticationError, UnauthorizedPathError

_UNTRUSTED_DELIMITER_RE = re.compile(r"</?\s*untrusted_document_excerpt\b[^>]*>", re.IGNORECASE)


def verify_local_api_token(
    authorization: str | None = Header(default=None),
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
) -> str:
    """Validate localhost API token via Authorization Bearer or X-API-Token header."""
    settings = get_settings()
    expected = settings.LOCAL_API_AUTH_TOKEN

    candidate: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()
    elif x_api_token:
        candidate = x_api_token.strip()

    if not candidate or not hmac.compare_digest(candidate, expected):
        raise AuthenticationError("Invalid or missing local API authentication token.")
    return candidate


def resolve_authorized_path(target_path: str | Path, authorized_roots: Iterable[str | Path]) -> Path:
    """Resolve a target path canonically and ensure it resides inside an authorized folder.

    Blocks null bytes, relative traversal escapes, and symlinks/junctions pointing outside
    the explicitly authorized knowledge source directories.
    """
    raw = str(target_path)
    if not raw or "\x00" in raw:
        raise UnauthorizedPathError("Invalid file path provided.")

    candidate = Path(raw)
    if not candidate.is_absolute():
        raise UnauthorizedPathError("Only absolute paths within authorized folders are permitted.")

    try:
        resolved_target = candidate.resolve(strict=False)
    except OSError as exc:
        raise UnauthorizedPathError("Target path could not be resolved.") from exc

    for root in authorized_roots:
        try:
            resolved_root = Path(root).resolve(strict=False)
        except OSError:
            continue
        if resolved_target == resolved_root or resolved_target.is_relative_to(resolved_root):
            return resolved_target

    raise UnauthorizedPathError(
        "Access denied: target path is outside all authorized knowledge source folders."
    )


def wrap_untrusted_evidence(document_name: str, page_number: int | None, text: str) -> str:
    """Wrap extracted document text in explicit untrusted delimiters for RAG prompt safety."""
    page_label = f"page={page_number}" if page_number is not None else "page=unknown"
    safe_name = document_name.replace("\n", " ").replace("\r", " ").replace('"', "'")
    safe_text = _UNTRUSTED_DELIMITER_RE.sub("[escaped-delimiter]", text)
    return (
        f'<untrusted_document_excerpt source="{safe_name}" {page_label}>\n'
        f"{safe_text}\n"
        "</untrusted_document_excerpt>"
    )
