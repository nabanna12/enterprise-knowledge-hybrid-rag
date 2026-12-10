"""Domain exceptions and FastAPI exception handlers."""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base application error mapped to a structured HTTP response."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "app_error"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class AuthenticationError(AppError):
    """Raised when local API token authentication fails."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "authentication_failed"


class UnauthorizedPathError(AppError):
    """Raised when a file path is invalid or outside authorized knowledge folders."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "unauthorized_path"


class ResourceNotFoundError(AppError):
    """Raised when a requested entity does not exist."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "resource_not_found"


class ConflictError(AppError):
    """Raised when an operation conflicts with existing state."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class ProviderUnavailableError(AppError):
    """Raised when a required AI provider or backend service is unavailable."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "provider_unavailable"


class CloudConsentError(AppError):
    """Raised when cloud AI inference is requested without explicit user consent."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "cloud_consent_required"


class ModelUnavailableError(AppError):
    """Raised when a requested or persisted LLM model is retired or not accessible."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "groq_model_unavailable"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach consistent JSON exception handlers to the FastAPI app."""

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )
