# Installation Guide

**Status:** Phase 1 Scaffold — Step-by-step developer and Windows end-user installation instructions will expand as each phase is verified.

## Prerequisites (Verified on Host)

- Windows 11 (64-bit)
- Python 3.12 (`C:\Users\Admin\AppData\Local\Python\pythoncore-3.12-64\python.exe`)
- Docker Desktop + Docker Compose v5+ (for PostgreSQL + `pgvector` and Redis during development)
- Node.js & npm (for React + Vite frontend)
- Rust & Cargo + Visual Studio 2022 MSVC Build Tools + Edge WebView2 (for Tauri 2 desktop shell)
- Ollama (`0.40+`) with `llama3.2:latest` for local LLM inference
- **Tesseract OCR** *(required before Phase 3 OCR)*:
  - Install via `winget install --id UB-Mannheim.TesseractOCR -e` or the UB-Mannheim Windows installer to `C:\Program Files\Tesseract-OCR\`.

## Recommended Workspace Setup

Set `C:\Users\Admin\.gemini\antigravity\scratch\enterprise-knowledge-ai` as the active IDE workspace.
