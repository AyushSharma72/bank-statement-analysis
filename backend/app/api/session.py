from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from app.core.config import settings
from app.services.reconciliation import ReconciliationReport
from app.services.session import (
    clear_session_cookies,
    get_session_manager,
    require_session,
    set_session_cookies,
)

router = APIRouter(prefix="/api", tags=["session"])


class SessionInitResponse(BaseModel):
    """Response returned when initializing or checking a session."""

    status: str
    csrf_token: str


class SessionStatusResponse(BaseModel):
    """Sanitized session metadata (no raw statement narrations)"""

    status: str
    has_statement: bool
    bank: str | None = None
    transaction_count: int = 0
    reconciliation: ReconciliationReport | None = None


class SessionDeleteResponse(BaseModel):
    """Confirmation returned after wiping a session."""

    status: str


@router.post("/session", response_model=SessionInitResponse)
async def init_session(request: Request, response: Response) -> SessionInitResponse:
    """Create or refresh a session and issue HttpOnly session + CSRF cookies."""
    manager = get_session_manager()
    existing_id = request.cookies.get(settings.session_cookie_name)
    session = manager.get_session(existing_id, refresh_ttl=True) if existing_id else None

    if session is None:
        session = manager.create_session()

    set_session_cookies(response, session)
    return SessionInitResponse(status="active", csrf_token=session.csrf_token)


@router.get("/session", response_model=SessionStatusResponse)
async def get_session_status(request: Request, response: Response) -> SessionStatusResponse:
    """Return sanitized metadata for the current session and refresh its 15m TTL."""
    session = require_session(request, verify_csrf=False)
    set_session_cookies(response, session)

    statement = session.statement
    return SessionStatusResponse(
        status="active",
        has_statement=statement is not None,
        bank=statement.metadata.bank if statement else None,
        transaction_count=len(statement.transactions) if statement else 0,
        reconciliation=session.reconciliation,
    )


@router.delete("/session", response_model=SessionDeleteResponse)
async def delete_session(request: Request, response: Response) -> SessionDeleteResponse:
    """Delete Now: immediately purge Redis session, drop vector store, and clear cookies."""
    session = require_session(request, verify_csrf=True)
    manager = get_session_manager()
    manager.delete_session(session.session_id)
    clear_session_cookies(response)
    return SessionDeleteResponse(status="deleted")
