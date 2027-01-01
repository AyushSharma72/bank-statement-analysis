import logging
import secrets
from typing import Any

import redis
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Request, Response
from pydantic import BaseModel

from app.core.config import settings
from app.core.errors import AppError
from app.models.statement import StatementData
from app.services.reconciliation import ReconciliationReport

logger = logging.getLogger("app.session")

_SESSION_KEY_PREFIX = "bsa:session:"


class SessionData(BaseModel):
    """Encrypted per-session state stored in Redis."""

    session_id: str
    csrf_token: str
    statement: StatementData | None = None
    reconciliation: ReconciliationReport | None = None


class SessionManager:
    """
    Manages isolated, Fernet-encrypted user sessions in Redis with a 15-minute
    sliding TTL and per-session in-memory vector store cleanup.
    """

    def __init__(
        self,
        redis_client: redis.Redis,
        fernet: Fernet,
        ttl_seconds: int = settings.session_ttl_seconds,
    ) -> None:
        self._redis = redis_client
        self._fernet = fernet
        self._ttl_seconds = ttl_seconds
        self._vector_stores: dict[str, Any] = {}

    def _redis_key(self, session_id: str) -> str:
        return f"{_SESSION_KEY_PREFIX}{session_id}"

    def _encrypt(self, session: SessionData) -> bytes:
        payload = session.model_dump_json().encode("utf-8")
        return self._fernet.encrypt(payload)

    def _decrypt(self, token: bytes) -> SessionData | None:
        try:
            raw = self._fernet.decrypt(token)
            return SessionData.model_validate_json(raw)
        except (InvalidToken, ValueError):
            return None

    def create_session(self) -> SessionData:
        """Create a new cryptographically random session and store it encrypted in Redis."""
        session = SessionData(
            session_id=secrets.token_urlsafe(32),
            csrf_token=secrets.token_urlsafe(32),
        )
        self.save_session(session)
        return session

    def get_session(self, session_id: str, *, refresh_ttl: bool = True) -> SessionData | None:
        """Retrieve and decrypt a session by ID, refreshing its 15-minute sliding TTL."""
        if not session_id:
            return None
        key = self._redis_key(session_id)
        encrypted = self._redis.get(key)
        if encrypted is None:
            return None

        session = self._decrypt(encrypted)
        if session is None or session.session_id != session_id:
            return None

        if refresh_ttl:
            self._redis.expire(key, self._ttl_seconds)

        return session

    def save_session(self, session: SessionData) -> None:
        """Encrypt and persist session state with the configured TTL."""
        key = self._redis_key(session.session_id)
        encrypted = self._encrypt(session)
        self._redis.setex(key, self._ttl_seconds, encrypted)

    def delete_session(self, session_id: str) -> bool:
        """Immediately purge the Redis key and drop any in-memory vector store."""
        self.drop_vector_store(session_id)
        if not session_id:
            return False
        deleted = self._redis.delete(self._redis_key(session_id))
        return bool(deleted)

    def set_vector_store(self, session_id: str, store: Any) -> None:
        """Attach an in-memory vector store to a session."""
        self._vector_stores[session_id] = store

    def get_vector_store(self, session_id: str) -> Any | None:
        """Retrieve the in-memory vector store for a session, if any."""
        return self._vector_stores.get(session_id)

    def drop_vector_store(self, session_id: str) -> None:
        """Drop any in-memory vector store associated with a session."""
        self._vector_stores.pop(session_id, None)


def _build_fernet() -> Fernet:
    if settings.session_encryption_key:
        return Fernet(settings.session_encryption_key.encode("utf-8"))
    return Fernet(Fernet.generate_key())


_session_manager: SessionManager | None = None


def get_session_manager() -> SessionManager:
    """Return the active SessionManager singleton."""
    global _session_manager
    if _session_manager is None:
        client = redis.Redis.from_url(settings.redis_url, decode_responses=False)
        _session_manager = SessionManager(
            redis_client=client,
            fernet=_build_fernet(),
            ttl_seconds=settings.session_ttl_seconds,
        )
    return _session_manager


def set_session_manager(manager: SessionManager | None) -> None:
    """Override the active SessionManager (used in tests)."""
    global _session_manager
    _session_manager = manager


def set_session_cookies(response: Response, session: SessionData) -> None:
    """Attach HttpOnly/Secure/SameSite=Lax session cookie and readable CSRF cookie."""
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session.session_id,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=session.csrf_token,
        max_age=settings.session_ttl_seconds,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    """Clear session and CSRF cookies from the client."""
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def require_session(request: Request, *, verify_csrf: bool = False) -> SessionData:
    """
    Load the authenticated session from the HttpOnly cookie, refresh its TTL,
    and optionally enforce X-CSRF-Token validation on state-changing requests.
    """
    session_id = request.cookies.get(settings.session_cookie_name)
    if not session_id:
        raise AppError(
            code="SESSION_REQUIRED",
            message="No active session. Please upload a statement first.",
            status_code=401,
        )

    manager = get_session_manager()
    session = manager.get_session(session_id, refresh_ttl=True)
    if session is None:
        raise AppError(
            code="SESSION_EXPIRED",
            message="Your session has expired or was deleted.",
            status_code=401,
        )

    if verify_csrf:
        csrf_header = request.headers.get(settings.csrf_header_name)
        if not csrf_header or not secrets.compare_digest(csrf_header, session.csrf_token):
            raise AppError(
                code="CSRF_INVALID",
                message="Missing or invalid CSRF token.",
                status_code=403,
            )

    return session
