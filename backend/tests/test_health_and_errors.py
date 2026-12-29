import json
import logging

from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import BadRequestError
from app.core.logging import JsonFormatter, PIISafeFilter
from app.main import create_app


class _SamplePayload(BaseModel):
    secret_note: str


def _build_test_client() -> TestClient:
    app = create_app()

    test_router = APIRouter()

    @test_router.get("/_test/bad-request")
    async def trigger_bad_request() -> None:
        raise BadRequestError(message="Invalid PDF header", code="INVALID_PDF")

    @test_router.get("/_test/crash")
    async def trigger_crash() -> None:
        raise RuntimeError("sensitive internal detail: account 1234567890")

    @test_router.post("/_test/validate")
    async def trigger_validation(payload: _SamplePayload) -> dict[str, str]:
        return {"ok": payload.secret_note}

    app.include_router(test_router)
    return TestClient(app, raise_server_exceptions=False)


def test_health_endpoint() -> None:
    client = _build_test_client()
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "bank-statement-analyzer"}
    assert "X-Request-ID" in response.headers


def test_app_error_returns_structured_envelope() -> None:
    client = _build_test_client()
    response = client.get("/_test/bad-request", headers={"X-Request-ID": "req-123"})
    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "INVALID_PDF",
            "message": "Invalid PDF header",
            "request_id": "req-123",
        }
    }


def test_unhandled_exception_hides_internal_details(caplog) -> None:
    client = _build_test_client()
    with caplog.at_level(logging.ERROR):
        response = client.get("/_test/crash")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["message"] == "An unexpected internal error occurred."
    assert "1234567890" not in response.text
    assert "1234567890" not in caplog.text


def test_validation_error_does_not_echo_input(caplog) -> None:
    client = _build_test_client()
    with caplog.at_level(logging.WARNING):
        response = client.post("/_test/validate", json={"wrong_field": "my_secret_pan_ABCDE1234F"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "my_secret_pan_ABCDE1234F" not in response.text
    assert "my_secret_pan_ABCDE1234F" not in caplog.text


def test_logging_strips_forbidden_pii_fields_and_query_params(caplog) -> None:
    client = _build_test_client()
    with caplog.at_level(logging.INFO, logger="app.http"):
        response = client.get("/health?token=supersecret&email=user@example.com")

    assert response.status_code == 200
    assert "supersecret" not in caplog.text
    assert "user@example.com" not in caplog.text

    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Test message",
        args=(),
        exc_info=None,
    )
    record.password = "my-secret-password"
    record.upi_id = "ayush@okicici"
    record.method = "GET"
    record.path = "/health"

    pii_filter = PIISafeFilter()
    assert pii_filter.filter(record) is True
    formatted = json.loads(JsonFormatter().format(record))

    assert "password" not in formatted
    assert "upi_id" not in formatted
    assert formatted["method"] == "GET"
    assert formatted["path"] == "/health"
