from collections.abc import Generator

import fakeredis
import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.services.session import SessionManager, set_session_manager


@pytest.fixture(autouse=True)
def isolated_fake_redis_session_manager() -> Generator[SessionManager, None, None]:
    """Provide an isolated FakeRedis-backed SessionManager for every test."""
    fake_redis = fakeredis.FakeRedis(decode_responses=False)
    manager = SessionManager(
        redis_client=fake_redis,
        fernet=Fernet(Fernet.generate_key()),
        ttl_seconds=settings.session_ttl_seconds,
    )
    set_session_manager(manager)
    try:
        yield manager
    finally:
        set_session_manager(None)
