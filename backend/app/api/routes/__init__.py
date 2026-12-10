"""API v1 router registry."""

from fastapi import APIRouter

from app.api.routes.chat import chat_router, conversations_router
from app.api.routes.documents import router as documents_router
from app.api.routes.evaluation import router as evaluation_router
from app.api.routes.health import router as health_router
from app.api.routes.inference import router as inference_router
from app.api.routes.live_comparison import router as live_comparison_router
from app.api.routes.monitoring import router as monitoring_router
from app.api.routes.search import router as search_router
from app.api.routes.settings import router as settings_router
from app.api.routes.sources import router as sources_router
from app.api.routes.system import router as system_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(inference_router)
api_router.include_router(system_router)
api_router.include_router(sources_router)
api_router.include_router(documents_router)
api_router.include_router(live_comparison_router)
api_router.include_router(search_router)
api_router.include_router(chat_router)
api_router.include_router(conversations_router)
api_router.include_router(settings_router)
api_router.include_router(monitoring_router)
api_router.include_router(evaluation_router)
