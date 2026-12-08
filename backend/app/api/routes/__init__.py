"""API v1 router registry."""

from fastapi import APIRouter

from app.api.routes.documents import router as documents_router
from app.api.routes.health import router as health_router
from app.api.routes.sources import router as sources_router
from app.api.routes.system import router as system_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(system_router)
api_router.include_router(sources_router)
api_router.include_router(documents_router)
