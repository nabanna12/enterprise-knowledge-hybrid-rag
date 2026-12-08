"""FastAPI application entrypoint and lifecycle management."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import api_router
from app.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database import SessionLocal, ensure_pgvector_extension, initialize_default_records
from app.monitoring.watcher import get_watcher_manager

settings = get_settings()
configure_logging(settings.LOG_LEVEL)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Verify database readiness and seed idempotent defaults without destroying data."""
    logger.info("Starting %s backend (env=%s)", settings.APP_NAME, settings.APP_ENV)
    try:
        ensure_pgvector_extension()
        db = SessionLocal()
        try:
            initialize_default_records(db)
        finally:
            db.close()
        logger.info("Database connectivity and default initialization verified.")
    except Exception as exc:
        logger.warning("Startup database check deferred or degraded: %s", exc)

    yield

    get_watcher_manager().stop()
    logger.info("Shutting down %s backend cleanly.", settings.APP_NAME)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        description="Local-first Enterprise Knowledge Search and Hybrid RAG API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Token"],
    )

    register_exception_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
