"""Phase 10 full End-to-End acceptance suite against live Uvicorn + Celery (--pool=solo) + PostgreSQL + Redis + Ollama."""

import os
from pathlib import Path
import subprocess
import sys
import time

from docx import Document as DocxDocument
import fitz
import httpx

from app.config import get_settings


def _wait_for_http(url: str, *, timeout: float = 35.0, proc: subprocess.Popen | None = None) -> None:
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=2.0) as client:
        while time.monotonic() < deadline:
            if proc is not None and proc.poll() is not None:
                out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
                raise RuntimeError(f"Process exited early (code={proc.returncode}):\n{out}")
            try:
                resp = client.get(url)
                if resp.status_code == 200:
                    return
            except Exception:
                pass
            time.sleep(0.3)
    raise TimeoutError(f"Service at {url} did not become ready within {timeout}s.")


def _create_sample_pdf(path: Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(path)
    doc.close()


def _create_sample_docx(path: Path, heading: str, body: str) -> None:
    doc = DocxDocument()
    doc.add_heading(heading, level=1)
    doc.add_paragraph(body)
    doc.save(path)


def test_phase10_live_uvicorn_celery_multiformat_rag_and_reconcile_e2e(tmp_path: Path) -> None:
    settings = get_settings()
    backend_dir = Path(__file__).resolve().parent.parent
    repo_root = backend_dir.parent
    python_exe = sys.executable
    headers = {"Authorization": f"Bearer {settings.LOCAL_API_AUTH_TOKEN}"}

    corpus = tmp_path / "e2e_corpus"
    corpus.mkdir()
    _create_sample_pdf(
        corpus / "benefits.pdf",
        "Remote Work Benefit: Full-time staff receive a quarterly equipment stipend of 850 USD.",
    )
    _create_sample_docx(
        corpus / "security_handbook.docx",
        "Access Control Policy",
        "Workstation disks must use BitLocker encryption and local API tokens must never be logged.",
    )
    (corpus / "rates.csv").write_text(
        "category,limit_usd\nclient_travel_meal,75\nhome_internet_monthly,60\n",
        encoding="utf-8",
    )
    (corpus / "~$temp_lock.docx").write_text("office lock", encoding="utf-8")
    (corpus / "ignore_me.exe").write_bytes(b"MZ")

    port = 18010
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()

    celery_proc = subprocess.Popen(
        [
            python_exe,
            "-m",
            "celery",
            "-A",
            "app.workers.celery_app:celery_app",
            "worker",
            "--pool=solo",
            "--loglevel=warning",
        ],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    uvicorn_proc = subprocess.Popen(
        [
            python_exe,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    source_id: str | None = None
    conversation_id: str | None = None

    try:
        _wait_for_http(f"{base_url}/api/v1/health", timeout=35.0, proc=uvicorn_proc)

        with httpx.Client(base_url=base_url, timeout=60.0, trust_env=False) as client:
            # 1. Detailed health & desktop frontend build artifact check
            health = client.get("/api/v1/health/detailed", headers=headers)
            assert health.status_code == 200
            assert health.json()["status"] == "ok"
            assert (repo_root / "desktop" / "dist" / "index.html").is_file()

            # CORS check for Tauri Vite dev origin
            cors_resp = client.options(
                "/api/v1/health",
                headers={
                    "Origin": "http://127.0.0.1:1420",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert cors_resp.headers.get("access-control-allow-origin") == "http://127.0.0.1:1420"

            # 2. Live Celery --pool=solo worker-ping roundtrip
            ping_resp = client.post(
                "/api/v1/system/worker-ping",
                json={"message": "phase10-e2e", "wait_seconds": 15.0},
                headers=headers,
            )
            assert ping_resp.status_code == 202
            assert ping_resp.json()["status"] == "completed"
            assert ping_resp.json()["result_summary"]["status"] == "pong"

            # 3. Authorize folder & trigger async Celery scan
            src_resp = client.post(
                "/api/v1/sources",
                json={"folder_path": str(corpus), "name": "Phase 10 E2E Corpus"},
                headers=headers,
            )
            assert src_resp.status_code == 201
            source_id = src_resp.json()["id"]

            scan_resp = client.post(
                f"/api/v1/sources/{source_id}/scan",
                json={"run_async": True, "wait_seconds": 25.0},
                headers=headers,
            )
            assert scan_resp.status_code == 202
            job_id = scan_resp.json()["id"]

            job_data = scan_resp.json()
            deadline = time.monotonic() + 30.0
            while job_data["status"] in ("queued", "running") and time.monotonic() < deadline:
                time.sleep(0.4)
                job_data = client.get(f"/api/v1/system/jobs/{job_id}", headers=headers).json()

            assert job_data["status"] == "completed"
            assert job_data["result_summary"]["extracted"] == 3
            assert job_data["result_summary"]["skipped_unsupported"] == 1

            # 4. Browse, preview, and inspect chunks/embeddings
            docs_resp = client.get(f"/api/v1/documents?source_id={source_id}", headers=headers)
            assert docs_resp.status_code == 200
            docs_body = docs_resp.json()
            assert docs_body["total"] == 3
            pdf_doc = next(d for d in docs_body["items"] if d["file_name"] == "benefits.pdf")

            preview = client.get(f"/api/v1/documents/{pdf_doc['id']}/preview", headers=headers)
            assert preview.status_code == 200
            assert "850 USD" in preview.json()["pages"][0]["text"]

            chunks = client.get(f"/api/v1/documents/{pdf_doc['id']}/chunks", headers=headers)
            assert chunks.status_code == 200
            assert chunks.json()[0]["has_embedding"] is True
            assert chunks.json()[0]["embedding_dimension"] == 384

            # 5. Hybrid search across formats
            search_resp = client.post(
                "/api/v1/search",
                json={
                    "query": "BitLocker disk encryption",
                    "mode": "hybrid",
                    "top_k": 3,
                    "filters": {"source_ids": [source_id]},
                },
                headers=headers,
            )
            assert search_resp.status_code == 200
            assert search_resp.json()["results"][0]["file_name"] == "security_handbook.docx"

            # 6. Grounded RAG Q&A via live Ollama + citations + insufficient evidence refusal
            chat_resp = client.post(
                "/api/v1/chat",
                json={
                    "query": "What is the quarterly equipment stipend for full-time staff?",
                    "mode": "hybrid",
                    "top_k": 3,
                    "filters": {"source_ids": [source_id]},
                },
                headers=headers,
            )
            assert chat_resp.status_code == 200
            chat_data = chat_resp.json()
            conversation_id = chat_data["conversation_id"]
            assert chat_data["insufficient_evidence"] is False
            assert chat_data["provider_name"] == "ollama"
            assert "850" in chat_data["answer"]
            assert chat_data["citations"][0]["file_name_snapshot"] == "benefits.pdf"

            refusal_resp = client.post(
                "/api/v1/chat",
                json={
                    "query": "How do you bake a chocolate souffle?",
                    "conversation_id": conversation_id,
                    "filters": {"source_ids": [source_id]},
                },
                headers=headers,
            )
            assert refusal_resp.status_code == 200
            assert refusal_resp.json()["insufficient_evidence"] is True

            # 7. Settings consent check + async Celery reconciliation
            blocked_cloud = client.patch(
                "/api/v1/settings",
                json={"ai_mode": "cloud_only", "cloud_consent_granted": False},
                headers=headers,
            )
            assert blocked_cloud.status_code == 403

            (corpus / "added_later.txt").write_text(
                "Emergency contact extension is 4400.", encoding="utf-8"
            )
            rec_resp = client.post(
                "/api/v1/monitoring/reconcile",
                json={"run_async": True, "wait_seconds": 25.0},
                headers=headers,
            )
            assert rec_resp.status_code == 202
            assert rec_resp.json()["status"] == "completed"
            assert (
                client.get(f"/api/v1/documents?source_id={source_id}", headers=headers).json()["total"]
                == 4
            )
    finally:
        try:
            with httpx.Client(base_url=base_url, timeout=10.0) as cleanup_client:
                if conversation_id is not None:
                    cleanup_client.delete(
                        f"/api/v1/conversations/{conversation_id}", headers=headers
                    )
                if source_id is not None:
                    cleanup_client.delete(f"/api/v1/sources/{source_id}", headers=headers)
        except Exception:
            pass

        for proc in (uvicorn_proc, celery_proc):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
