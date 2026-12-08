"""Actual integration tests for Phase 3 sources, scanning, extraction, and document preview."""

from pathlib import Path

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import fitz
import openpyxl

from app.config import get_settings
from app.main import app


def test_phase3_sources_scan_browse_preview_pause_and_cleanup(tmp_path: Path) -> None:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    folder = tmp_path / "knowledge_docs"
    folder.mkdir()

    # Create sample PDF, DOCX, TXT, XLSX, and one corrupted PDF
    pdf_path = folder / "guide.pdf"
    pdf = fitz.open()
    p1 = pdf.new_page()
    p1.insert_text((72, 72), "Enterprise Knowledge AI Phase 3 PDF content.")
    pdf.save(str(pdf_path))
    pdf.close()

    docx_path = folder / "specs.docx"
    d = DocxDocument()
    d.add_heading("System Specs", level=1)
    d.add_paragraph("Local-first hybrid RAG architecture.")
    d.save(str(docx_path))

    txt_path = folder / "readme.txt"
    txt_path.write_text("Plain text deployment notes.", encoding="utf-8")

    xlsx_path = folder / "costs.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Budget"
    ws.append(["Item", "Cost"])
    ws.append(["Storage", 0])
    wb.save(str(xlsx_path))

    bad_pdf = folder / "corrupted.pdf"
    bad_pdf.write_bytes(b"%PDF-broken")

    source_id: str | None = None
    with TestClient(app) as client:
        try:
            # 1. Reject relative or missing folder paths
            bad_req = client.post("/api/v1/sources", json={"folder_path": "relative/path"}, headers=headers)
            assert bad_req.status_code == 400

            # 2. Authorize folder
            create_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder), "name": "Phase 3 Test Folder"},
                headers=headers,
            )
            assert create_resp.status_code == 201
            source_data = create_resp.json()
            source_id = source_data["id"]

            # Duplicate folder rejected with 409
            dup_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(folder)},
                headers=headers,
            )
            assert dup_resp.status_code == 409

            # 3. Run synchronous scan & extraction via API
            scan_resp = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert scan_resp.status_code == 202
            job = scan_resp.json()
            assert job["status"] == "completed"
            assert job["result_summary"]["total_files"] == 5
            assert job["result_summary"]["extracted"] == 4
            assert job["result_summary"]["failed"] == 1

            # 4. Browse documents & filter by extension
            docs_resp = client.get(
                f"/api/v1/documents?source_id={source_id}",
                headers=headers,
            )
            assert docs_resp.status_code == 200
            docs_body = docs_resp.json()
            assert docs_body["total"] == 5

            pdf_docs = client.get(
                f"/api/v1/documents?source_id={source_id}&extension=pdf&extraction_status=completed",
                headers=headers,
            ).json()
            assert pdf_docs["total"] == 1
            guide_id = pdf_docs["items"][0]["id"]

            # 5. Preview PDF document
            preview_resp = client.get(f"/api/v1/documents/{guide_id}/preview", headers=headers)
            assert preview_resp.status_code == 200
            preview = preview_resp.json()
            assert preview["extraction_status"] == "completed"
            assert "Phase 3 PDF content" in preview["pages"][0]["text"]

            # 6. Pause & resume
            pause_resp = client.post(f"/api/v1/sources/{source_id}/pause", headers=headers)
            assert pause_resp.status_code == 200
            assert pause_resp.json()["is_paused"] is True

            paused_scan = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            )
            assert paused_scan.status_code == 409

            resume_resp = client.post(f"/api/v1/sources/{source_id}/resume", headers=headers)
            assert resume_resp.status_code == 200
            assert resume_resp.json()["is_paused"] is False

            # 7. Delete one file on disk and re-scan -> unchanged files skipped, deleted removed
            txt_path.unlink()
            rescan_resp = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": False},
                headers=headers,
            ).json()
            assert rescan_resp["result_summary"]["removed"] == 1
            assert rescan_resp["result_summary"]["skipped_unchanged"] == 3
        finally:
            if source_id is not None:
                client.delete(f"/api/v1/sources/{source_id}", headers=headers)
