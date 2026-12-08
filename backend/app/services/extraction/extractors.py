"""Read-only multi-format document extraction engine with OCR fallback."""

import csv
import io
import logging
from pathlib import Path
import zipfile

from docx import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
import fitz  # PyMuPDF
import openpyxl
from PIL import Image, UnidentifiedImageError
import pandas as pd
from pptx import Presentation

from app.services.extraction.models import ExtractedPage, ExtractionResult
from app.services.extraction.ocr import is_tesseract_available, ocr_image
from app.services.file_scanner.scanner import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"})
TEXT_EXTENSIONS = frozenset({".txt", ".md"})


def _format_table_rows(rows: list[list[str]]) -> str:
    """Format extracted table rows into readable pipe-delimited Markdown-like text."""
    cleaned_rows = [
        [str(cell or "").replace("\n", " ").strip() for cell in row]
        for row in rows
        if any(str(cell or "").strip() for cell in row)
    ]
    if not cleaned_rows:
        return ""
    lines = [" | ".join(r) for r in cleaned_rows]
    return "\n".join(lines)


def _finalize_result(
    pages: list[ExtractedPage],
    *,
    title: str | None = None,
    author: str | None = None,
    warnings: list[str] | None = None,
    extra_metadata: dict | None = None,
) -> ExtractionResult:
    all_headings: list[str] = []
    ocr_pages: list[int] = []
    tables_count = 0
    page_texts: list[str] = []

    for page in pages:
        all_headings.extend(page.headings)
        tables_count += len(page.tables)
        if page.ocr_used:
            ocr_pages.append(page.page_number)
        if page.text.strip():
            page_texts.append(page.text.strip())

    full_text = "\n\n".join(page_texts).strip()
    status = "completed" if full_text else "empty"

    return ExtractionResult(
        status=status,
        pages=pages,
        full_text=full_text,
        headings=list(dict.fromkeys(h for h in all_headings if h)),
        tables_count=tables_count,
        page_count=len(pages),
        title=title or None,
        author=author or None,
        ocr_used=bool(ocr_pages),
        ocr_pages=ocr_pages,
        warnings=warnings or [],
        extra_metadata=extra_metadata or {},
    )


def extract_pdf(file_path: Path, tesseract_cmd: str | None = None) -> ExtractionResult:
    """Extract text, tables, metadata, and scanned-page OCR from a PDF."""
    warnings: list[str] = []
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        return ExtractionResult(status="failed", error_message=f"Failed to open PDF: {exc}")

    try:
        if doc.needs_pass or doc.is_encrypted:
            return ExtractionResult(
                status="failed",
                error_message="Document is password-protected or encrypted.",
            )

        meta = doc.metadata or {}
        title = (meta.get("title") or "").strip() or None
        author = (meta.get("author") or "").strip() or None
        ocr_ready = None  # checked lazily only if a scanned page is encountered
        pages: list[ExtractedPage] = []

        for idx in range(len(doc)):
            page_num = idx + 1
            page = doc.load_page(idx)
            raw_text = (page.get_text("text") or "").strip()
            tables: list[str] = []

            try:
                finder = page.find_tables()
                if finder and finder.tables:
                    for tbl in finder.tables:
                        formatted = _format_table_rows(tbl.extract())
                        if formatted:
                            tables.append(formatted)
            except Exception as exc:
                warnings.append(f"Page {page_num} table extraction warning: {exc}")

            ocr_used = False
            combined_text = raw_text
            if len(raw_text) < 25 and (page.get_images(full=False) or not raw_text):
                if ocr_ready is None:
                    ocr_ready = is_tesseract_available(tesseract_cmd)
                if ocr_ready:
                    try:
                        pix = page.get_pixmap(dpi=200)
                        img = Image.open(io.BytesIO(pix.tobytes("png")))
                        ocr_text = ocr_image(img, configured_cmd=tesseract_cmd)
                        if ocr_text:
                            combined_text = ocr_text
                            ocr_used = True
                    except Exception as exc:
                        warnings.append(f"Page {page_num} OCR warning: {exc}")
                elif not raw_text:
                    warnings.append(
                        f"Page {page_num} appears scanned/image-only, but Tesseract OCR is unavailable."
                    )

            if tables:
                table_block = "\n\n".join(f"[Table]\n{t}" for t in tables)
                combined_text = f"{combined_text}\n\n{table_block}".strip()

            pages.append(
                ExtractedPage(
                    page_number=page_num,
                    text=combined_text,
                    tables=tables,
                    ocr_used=ocr_used,
                )
            )

        return _finalize_result(
            pages,
            title=title,
            author=author,
            warnings=warnings,
            extra_metadata={"format": "pdf"},
        )
    except Exception as exc:
        return ExtractionResult(status="failed", error_message=f"PDF extraction failed: {exc}")
    finally:
        doc.close()


def extract_docx(file_path: Path) -> ExtractionResult:
    """Extract ordered paragraphs, headings, tables, and core properties from DOCX."""
    try:
        doc = DocxDocument(str(file_path))
    except zipfile.BadZipFile:
        return ExtractionResult(
            status="failed",
            error_message="Corrupted or invalid DOCX archive.",
        )
    except Exception as exc:
        msg = str(exc)
        if "encrypt" in msg.lower() or "password" in msg.lower():
            return ExtractionResult(
                status="failed",
                error_message="Document is password-protected or encrypted.",
            )
        return ExtractionResult(status="failed", error_message=f"Failed to open DOCX: {exc}")

    headings: list[str] = []
    tables: list[str] = []
    blocks: list[str] = []

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name if para.style else "") or ""
            if style_name.lower().startswith("heading") or style_name.lower() == "title":
                headings.append(text)
            blocks.append(text)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            formatted = _format_table_rows(rows)
            if formatted:
                tables.append(formatted)
                blocks.append(f"[Table]\n{formatted}")

    title = (doc.core_properties.title or "").strip() or None
    author = (doc.core_properties.author or "").strip() or None
    page = ExtractedPage(
        page_number=1,
        text="\n\n".join(blocks).strip(),
        headings=headings,
        tables=tables,
    )
    return _finalize_result(
        [page],
        title=title,
        author=author,
        extra_metadata={"format": "docx"},
    )


def extract_txt(file_path: Path) -> ExtractionResult:
    """Extract plain text or Markdown safely with encoding fallback."""
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        return ExtractionResult(status="failed", error_message=f"Failed to read text file: {exc}")

    if not raw:
        return ExtractionResult(status="empty", page_count=0, extra_metadata={"format": "text"})

    if b"\x00" in raw[:4096] and not (raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff")):
        return ExtractionResult(
            status="failed",
            error_message="File contains binary null bytes and is not valid plain text.",
        )

    decoded: str | None = None
    used_encoding = "utf-8"
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            decoded = raw.decode(enc)
            used_encoding = enc
            break
        except UnicodeDecodeError:
            continue

    if decoded is None:
        return ExtractionResult(status="failed", error_message="Unable to decode text file encoding.")

    headings = [
        line.lstrip("#").strip()
        for line in decoded.splitlines()
        if line.lstrip().startswith("#") and line.lstrip("#").strip()
    ]
    page = ExtractedPage(page_number=1, text=decoded.strip(), headings=headings[:50])
    return _finalize_result(
        [page],
        extra_metadata={"format": "text", "encoding": used_encoding},
    )


def extract_csv(file_path: Path) -> ExtractionResult:
    """Extract structured rows and column summary from CSV."""
    try:
        raw = file_path.read_bytes()
        if not raw.strip():
            return ExtractionResult(status="empty", page_count=0, extra_metadata={"format": "csv"})

        text_content = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text_content = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text_content is None:
            return ExtractionResult(status="failed", error_message="Unable to decode CSV encoding.")

        df = pd.read_csv(io.StringIO(text_content), dtype=str, keep_default_na=False)
        columns = [str(c) for c in df.columns.tolist()]
        rows = [columns] + df.values.tolist()
        formatted = _format_table_rows(rows)
        header_line = f"Columns: {', '.join(columns)}" if columns else ""
        combined = f"{header_line}\n\n{formatted}".strip()
        page = ExtractedPage(
            page_number=1,
            text=combined,
            headings=columns,
            tables=[formatted] if formatted else [],
        )
        return _finalize_result(
            [page],
            extra_metadata={"format": "csv", "columns": columns, "row_count": len(df)},
        )
    except csv.Error as exc:
        return ExtractionResult(status="failed", error_message=f"Malformed CSV file: {exc}")
    except Exception as exc:
        return ExtractionResult(status="failed", error_message=f"CSV extraction failed: {exc}")


def extract_xlsx(file_path: Path) -> ExtractionResult:
    """Extract worksheets read-only from XLSX using openpyxl."""
    wb = None
    try:
        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        pages: list[ExtractedPage] = []
        sheet_names = list(wb.sheetnames)

        for idx, sheet_name in enumerate(sheet_names, start=1):
            ws = wb[sheet_name]
            rows: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                str_row = ["" if v is None else str(v).strip() for v in row]
                if any(str_row):
                    rows.append(str_row)

            formatted = _format_table_rows(rows)
            sheet_text = f"Sheet: {sheet_name}\n{formatted}".strip() if formatted else ""
            pages.append(
                ExtractedPage(
                    page_number=idx,
                    text=sheet_text,
                    headings=[sheet_name],
                    tables=[formatted] if formatted else [],
                )
            )

        return _finalize_result(
            pages,
            extra_metadata={"format": "xlsx", "sheet_names": sheet_names},
        )
    except zipfile.BadZipFile:
        return ExtractionResult(status="failed", error_message="Corrupted or invalid XLSX workbook.")
    except Exception as exc:
        msg = str(exc)
        if "encrypt" in msg.lower() or "password" in msg.lower():
            return ExtractionResult(
                status="failed",
                error_message="Workbook is password-protected or encrypted.",
            )
        return ExtractionResult(status="failed", error_message=f"XLSX extraction failed: {exc}")
    finally:
        if wb is not None:
            wb.close()


def extract_pptx(file_path: Path) -> ExtractionResult:
    """Extract slide titles, text, tables, and speaker notes from PPTX."""
    try:
        prs = Presentation(str(file_path))
    except zipfile.BadZipFile:
        return ExtractionResult(status="failed", error_message="Corrupted or invalid PPTX archive.")
    except Exception as exc:
        msg = str(exc)
        if "encrypt" in msg.lower() or "password" in msg.lower():
            return ExtractionResult(
                status="failed",
                error_message="Presentation is password-protected or encrypted.",
            )
        return ExtractionResult(status="failed", error_message=f"Failed to open PPTX: {exc}")

    pages: list[ExtractedPage] = []
    for idx, slide in enumerate(prs.slides, start=1):
        slide_headings: list[str] = []
        slide_tables: list[str] = []
        parts: list[str] = []

        if slide.shapes.title and slide.shapes.title.text.strip():
            title_txt = slide.shapes.title.text.strip()
            slide_headings.append(title_txt)
            parts.append(title_txt)

        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt and txt not in parts:
                    parts.append(txt)
            if shape.has_table:
                rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                formatted = _format_table_rows(rows)
                if formatted:
                    slide_tables.append(formatted)
                    parts.append(f"[Table]\n{formatted}")

        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"[Notes]\n{notes}")

        pages.append(
            ExtractedPage(
                page_number=idx,
                text="\n\n".join(parts).strip(),
                headings=slide_headings,
                tables=slide_tables,
            )
        )

    title = (prs.core_properties.title or "").strip() or None
    author = (prs.core_properties.author or "").strip() or None
    return _finalize_result(
        pages,
        title=title,
        author=author,
        extra_metadata={"format": "pptx", "slide_count": len(pages)},
    )


def extract_image(file_path: Path, tesseract_cmd: str | None = None) -> ExtractionResult:
    """Extract text from a supported image file via Tesseract OCR."""
    try:
        with Image.open(str(file_path)) as img:
            width, height = img.size
            img_format = img.format
            if not is_tesseract_available(tesseract_cmd):
                return ExtractionResult(
                    status="failed",
                    error_message="Tesseract OCR binary is unavailable for image extraction.",
                )
            text = ocr_image(img, configured_cmd=tesseract_cmd)
    except UnidentifiedImageError:
        return ExtractionResult(status="failed", error_message="Corrupted or unreadable image file.")
    except Exception as exc:
        return ExtractionResult(status="failed", error_message=f"Image OCR failed: {exc}")

    page = ExtractedPage(page_number=1, text=text, ocr_used=True)
    return _finalize_result(
        [page],
        extra_metadata={"format": "image", "image_format": img_format, "width": width, "height": height},
    )


def extract_document(
    file_path: str | Path,
    *,
    max_file_size_mb: int = 100,
    tesseract_cmd: str | None = None,
) -> ExtractionResult:
    """Dispatch read-only extraction for any supported file format with boundary guards."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return ExtractionResult(status="failed", error_message=f"File not found: {path}")

    try:
        size = path.stat().st_size
    except OSError as exc:
        return ExtractionResult(status="failed", error_message=f"Cannot stat file: {exc}")

    if size == 0:
        return ExtractionResult(status="empty", page_count=0, warnings=["File is 0 bytes."])

    if size > max_file_size_mb * 1024 * 1024:
        return ExtractionResult(
            status="failed",
            error_message=f"File exceeds maximum size limit ({max_file_size_mb} MB).",
        )

    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return ExtractionResult(
            status="failed",
            error_message=f"Unsupported file format: '{ext}'.",
        )

    if ext == ".pdf":
        return extract_pdf(path, tesseract_cmd=tesseract_cmd)
    if ext == ".docx":
        return extract_docx(path)
    if ext in TEXT_EXTENSIONS:
        return extract_txt(path)
    if ext == ".csv":
        return extract_csv(path)
    if ext == ".xlsx":
        return extract_xlsx(path)
    if ext == ".pptx":
        return extract_pptx(path)
    if ext in IMAGE_EXTENSIONS:
        return extract_image(path, tesseract_cmd=tesseract_cmd)

    return ExtractionResult(status="failed", error_message=f"No extractor registered for '{ext}'.")
