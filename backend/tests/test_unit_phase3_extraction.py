"""Unit tests for Phase 3 file scanner, multi-format extractors, OCR, and edge cases."""

import io
from pathlib import Path

from docx import Document as DocxDocument
import fitz  # PyMuPDF
import openpyxl
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches

from app.services.extraction.extractors import extract_document
from app.services.extraction.ocr import is_tesseract_available
from app.services.file_scanner.scanner import compute_sha256, scan_authorized_folder


def _draw_readable_text_image(text_lines: list[str]) -> Image.Image:
    img = Image.new("RGB", (1000, 320), color="white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    y = 40
    for line in text_lines:
        draw.text((40, y), line, fill="black", font=font)
        y += 80
    return img


def test_extract_pdf_pages_metadata_and_original_unchanged(tmp_path: Path) -> None:
    pdf_path = tmp_path / "handbook.pdf"
    doc = fitz.open()
    doc.set_metadata({"title": "Employee Handbook", "author": "HR Team"})
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Section 1: Remote Work Policy\nEmployees may work remotely.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Section 2: Security Guidelines\nAlways encrypt laptops.")
    doc.save(str(pdf_path))
    doc.close()

    before_hash = compute_sha256(pdf_path)
    res = extract_document(pdf_path)
    after_hash = compute_sha256(pdf_path)

    assert before_hash == after_hash
    assert res.status == "completed"
    assert res.page_count == 2
    assert res.title == "Employee Handbook"
    assert res.author == "HR Team"
    assert "Remote Work Policy" in res.pages[0].text
    assert res.pages[0].page_number == 1
    assert "Security Guidelines" in res.pages[1].text
    assert res.pages[1].page_number == 2


def test_extract_password_protected_and_corrupted_pdf(tmp_path: Path) -> None:
    enc_path = tmp_path / "secret.pdf"
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 72), "Confidential")
    doc.save(
        str(enc_path),
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner123",
        user_pw="user123",
    )
    doc.close()

    enc_res = extract_document(enc_path)
    assert enc_res.status == "failed"
    assert enc_res.error_message is not None
    assert "password-protected" in enc_res.error_message.lower()

    corrupt_path = tmp_path / "broken.pdf"
    corrupt_path.write_bytes(b"%PDF-1.4\nnot-a-valid-pdf-body")
    corrupt_res = extract_document(corrupt_path)
    assert corrupt_res.status == "failed"
    assert corrupt_res.error_message is not None


def test_extract_docx_headings_tables_and_corrupted(tmp_path: Path) -> None:
    docx_path = tmp_path / "policy.docx"
    d = DocxDocument()
    d.core_properties.title = "IT Access Policy"
    d.core_properties.author = "Security Office"
    d.add_heading("Access Control", level=1)
    d.add_paragraph("Least privilege applies to all systems.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Role"
    tbl.cell(0, 1).text = "Access"
    tbl.cell(1, 0).text = "Intern"
    tbl.cell(1, 1).text = "Read-Only"
    d.save(str(docx_path))

    res = extract_document(docx_path)
    assert res.status == "completed"
    assert res.title == "IT Access Policy"
    assert "Access Control" in res.headings
    assert res.tables_count == 1
    assert "Intern | Read-Only" in res.full_text

    bad_docx = tmp_path / "corrupt.docx"
    bad_docx.write_bytes(b"not a zip archive")
    bad_res = extract_document(bad_docx)
    assert bad_res.status == "failed"


def test_extract_txt_csv_xlsx_pptx_and_edge_cases(tmp_path: Path) -> None:
    # TXT
    txt_path = tmp_path / "notes.txt"
    txt_path.write_text("# Architecture Notes\nHybrid RAG combines FTS and pgvector.", encoding="utf-8")
    txt_res = extract_document(txt_path)
    assert txt_res.status == "completed"
    assert "Architecture Notes" in txt_res.headings
    assert "Hybrid RAG" in txt_res.full_text

    # Empty file
    empty_path = tmp_path / "empty.txt"
    empty_path.write_bytes(b"")
    assert extract_document(empty_path).status == "empty"

    # Binary disguised as txt
    bin_txt = tmp_path / "binary.txt"
    bin_txt.write_bytes(b"MZ\x00\x00\x01\x02binary")
    assert extract_document(bin_txt).status == "failed"

    # CSV
    csv_path = tmp_path / "metrics.csv"
    csv_path.write_text("quarter,revenue\nQ1,120000\nQ2,145000\n", encoding="utf-8")
    csv_res = extract_document(csv_path)
    assert csv_res.status == "completed"
    assert csv_res.extra_metadata["row_count"] == 2
    assert "Q2 | 145000" in csv_res.full_text

    # XLSX
    xlsx_path = tmp_path / "budget.xlsx"
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.append(["Department", "Budget"])
    ws1.append(["Engineering", 50000])
    ws2 = wb.create_sheet("Hiring")
    ws2.append(["Role", "Count"])
    ws2.append(["Backend", 2])
    wb.save(str(xlsx_path))
    xlsx_res = extract_document(xlsx_path)
    assert xlsx_res.status == "completed"
    assert xlsx_res.page_count == 2
    assert xlsx_res.headings == ["Summary", "Hiring"]
    assert "Engineering | 50000" in xlsx_res.pages[0].text
    assert "Backend | 2" in xlsx_res.pages[1].text

    # PPTX
    pptx_path = tmp_path / "deck.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Quarterly Roadmap"
    slide.placeholders[1].text = "Deliver Phase 3 Extraction"
    tbl_shape = slide.shapes.add_table(2, 2, Inches(1), Inches(3), Inches(4), Inches(1))
    tbl_shape.table.cell(0, 0).text = "Milestone"
    tbl_shape.table.cell(0, 1).text = "Status"
    tbl_shape.table.cell(1, 0).text = "OCR"
    tbl_shape.table.cell(1, 1).text = "Active"
    slide.notes_slide.notes_text_frame.text = "Speaker note for slide one."
    prs.save(str(pptx_path))
    pptx_res = extract_document(pptx_path)
    assert pptx_res.status == "completed"
    assert pptx_res.page_count == 1
    assert "Quarterly Roadmap" in pptx_res.headings
    assert "Speaker note for slide one." in pptx_res.full_text
    assert "OCR | Active" in pptx_res.full_text


def test_ocr_image_and_scanned_pdf(tmp_path: Path) -> None:
    assert is_tesseract_available(), "Tesseract OCR must be installed on host for OCR test"

    # Standalone image OCR
    img = _draw_readable_text_image(["ENTERPRISE KNOWLEDGE", "INVOICE TOTAL 4290"])
    img_path = tmp_path / "scan.png"
    img.save(str(img_path))

    img_res = extract_document(img_path)
    assert img_res.status == "completed"
    assert img_res.ocr_used is True
    assert "4290" in img_res.full_text

    # Scanned PDF (image-only page, zero text layer)
    scanned_pdf = tmp_path / "scanned.pdf"
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    pdf = fitz.open()
    page = pdf.new_page(width=1000, height=320)
    page.insert_image(page.rect, stream=buf.getvalue())
    pdf.save(str(scanned_pdf))
    pdf.close()

    pdf_res = extract_document(scanned_pdf)
    assert pdf_res.status == "completed"
    assert pdf_res.ocr_used is True
    assert pdf_res.ocr_pages == [1]
    assert "4290" in pdf_res.full_text


def test_file_scanner_ignores_temp_and_unsupported(tmp_path: Path) -> None:
    (tmp_path / "valid.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "~$locked.docx").write_text("lock", encoding="utf-8")
    (tmp_path / "Thumbs.db").write_bytes(b"db")
    (tmp_path / "app.exe").write_bytes(b"MZ")

    scan = scan_authorized_folder(tmp_path)
    names = [f.file_name for f in scan.supported_files]
    assert names == ["valid.txt"]
    assert any(p.endswith("app.exe") for p in scan.skipped_unsupported)
