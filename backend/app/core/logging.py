import contextvars
import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

# Fields that must never appear in structured log extras.
FORBIDDEN_LOG_KEYS = frozenset(
    {
        "password",
        "secret",
        "token",
        "cookie",
        "cookies",
        "authorization",
        "body",
        "payload",
        "filename",
        "file_content",
        "narration",
        "account_number",
        "upi_id",
        "phone",
        "email",
        "pan",
        "user",
    }
)


class PIISafeFilter(logging.Filter):
    """Ensure request_id is attached and forbidden user-data fields are stripped."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_ctx.get()
        for key in FORBIDDEN_LOG_KEYS:
            if hasattr(record, key):
                delattr(record, key)
        return True


class JsonFormatter(logging.Formatter):
    """Emit structured JSON log lines without user information."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }

        for safe_field in ("method", "path", "status_code", "latency_ms", "error_code"):
            value = getattr(record, safe_field, None)
            if value is not None:
                log_entry[safe_field] = value

        return json.dumps(log_entry, ensure_ascii=True)


def setup_logging(level: str = "INFO") -> None:
    """Configure root and application loggers for PII-safe JSON output."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level.upper())

    # Replace existing handlers to avoid duplicate output or plain uvicorn formats.
    root_logger.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(PIISafeFilter())
    root_logger.addHandler(handler)

    # Silence uvicorn access logger; RequestContextMiddleware emits safe request logs instead.
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.handlers.clear()
    uvicorn_access.propagate = False
