"""Health and readiness API endpoints."""

from fastapi import APIRouter, Response, status
import redis

from app.api.dependencies import AppSettings, LocalAuthToken
from app.database import check_database_health
from app.schemas.health import ComponentStatus, DetailedHealthResponse, HealthResponse

router = APIRouter(prefix="/health", tags=["Health"])


def _check_redis(redis_url: str) -> ComponentStatus:
    client = None
    try:
        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        if client.ping():
            return ComponentStatus(status="up", detail="Redis ping succeeded")
        return ComponentStatus(status="down", detail="Redis ping returned false")
    except Exception as exc:  # pragma: no cover - integration failure path
        return ComponentStatus(status="down", detail=str(exc))
    finally:
        if client is not None:
            client.close()


def _collect_components(redis_url: str) -> tuple[bool, dict[str, ComponentStatus]]:
    db_ok, pgvector_ok, db_err = check_database_health()
    redis_status = _check_redis(redis_url)

    components = {
        "api": ComponentStatus(status="up", detail="FastAPI process responsive"),
        "postgres": ComponentStatus(
            status="up" if db_ok else "down",
            detail="Connected" if db_ok else db_err,
        ),
        "pgvector": ComponentStatus(
            status="up" if pgvector_ok else "down",
            detail="Extension loaded" if pgvector_ok else (db_err or "vector extension not found"),
        ),
        "redis": redis_status,
    }
    all_healthy = db_ok and pgvector_ok and redis_status.status == "up"
    return all_healthy, components


@router.get("", response_model=HealthResponse)
def get_health(response: Response, settings: AppSettings) -> HealthResponse:
    """Public localhost readiness check for desktop startup & monitoring."""
    all_healthy, components = _collect_components(settings.effective_redis_url)
    if not all_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if all_healthy else "degraded",
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        components=components,
    )


@router.get("/detailed", response_model=DetailedHealthResponse)
def get_detailed_health(
    response: Response,
    settings: AppSettings,
    _: LocalAuthToken,
) -> DetailedHealthResponse:
    """Authenticated detailed health check including non-secret AI/model summary."""
    all_healthy, components = _collect_components(settings.effective_redis_url)
    if not all_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return DetailedHealthResponse(
        status="ok" if all_healthy else "degraded",
        app_name=settings.APP_NAME,
        environment=settings.APP_ENV,
        components=components,
        ai_mode=settings.AI_MODE,
        embedding_model=settings.EMBEDDING_MODEL_NAME,
        embedding_dimension=settings.EMBEDDING_DIMENSION,
        openai_consent_granted=settings.OPENAI_CONSENT_GRANTED,
        openai_key_configured=bool(settings.OPENAI_API_KEY.strip()),
    )
