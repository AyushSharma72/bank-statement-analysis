import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import request_id_ctx

logger = logging.getLogger("app.errors")


class AppError(Exception):
    """Base application exception with a machine-readable error code."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class BadRequestError(AppError):
    """Raised when the client sends an invalid request."""

    def __init__(self, message: str = "Invalid request", code: str = "BAD_REQUEST") -> None:
        super().__init__(code=code, message=message, status_code=400)


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str = "Resource not found", code: str = "NOT_FOUND") -> None:
        super().__init__(code=code, message=message, status_code=404)


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id_ctx.get(),
            }
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers that never leak stack traces or user data."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "Application error handled",
            extra={"error_code": exc.code, "status_code": exc.status_code},
        )
        return _error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        # Intentionally omit raw input values from logs and response to avoid echoing PII.
        logger.warning(
            "Request validation failed",
            extra={"error_code": "VALIDATION_ERROR", "status_code": 422},
        )
        return _error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request validation failed.",
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _error_response(
            status_code=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            message=detail,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        # Log only the exception class name—never the exception message or trace—to avoid PII leaks.
        logger.error(
            "Unhandled server exception: %s",
            type(exc).__name__,
            extra={"error_code": "INTERNAL_ERROR", "status_code": 500},
        )
        return _error_response(
            status_code=500,
            code="INTERNAL_ERROR",
            message="An unexpected internal error occurred.",
        )


def error_envelope_example() -> dict[str, Any]:
    """Schema helper for OpenAPI documentation if needed."""
    return {"error": {"code": "ERROR_CODE", "message": "Human readable message", "request_id": "-"}}
