"""Tesseract OCR integration wrapper for scanned PDFs and images."""

import logging
from pathlib import Path
import shutil

from PIL import Image
import pytesseract

from app.config import get_settings

logger = logging.getLogger(__name__)


def resolve_tesseract_command(configured_cmd: str | None = None) -> str | None:
    """Find tesseract.exe from config, PATH, or standard Windows install locations."""
    candidates: list[str] = []
    if configured_cmd:
        candidates.append(configured_cmd)
    which_path = shutil.which("tesseract")
    if which_path:
        candidates.append(which_path)
    candidates.extend(
        [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ]
    )

    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def is_tesseract_available(configured_cmd: str | None = None) -> bool:
    """Return True if a usable Tesseract OCR binary is available on the host."""
    cmd = configured_cmd or get_settings().TESSERACT_CMD
    resolved = resolve_tesseract_command(cmd)
    if not resolved:
        return False
    pytesseract.pytesseract.tesseract_cmd = resolved
    try:
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def ocr_image(image: Image.Image, configured_cmd: str | None = None) -> str:
    """Run Tesseract OCR on a PIL Image in read-only memory."""
    cmd = configured_cmd or get_settings().TESSERACT_CMD
    resolved = resolve_tesseract_command(cmd)
    if not resolved:
        raise RuntimeError(
            "Tesseract OCR binary (tesseract.exe) is not installed or configured."
        )
    pytesseract.pytesseract.tesseract_cmd = resolved

    prepared = image.convert("RGB") if image.mode not in ("RGB", "L") else image
    text = pytesseract.image_to_string(prepared, lang="eng")
    return text.strip()
