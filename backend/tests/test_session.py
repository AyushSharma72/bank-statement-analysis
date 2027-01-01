import io

import pikepdf
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app
from app.services.session import SessionManager


def _make_sample_pdf() -> bytes:
    pdf = pikepdf.Pdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    page["/Resources"] = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(
            F1=pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type1,
                BaseFont=pikepdf.Name.Helvetica,
            )
        )
    )
    stream = b"BT /F1 12 Tf 72 720 Td (State Bank of India Statement) Tj ET"
    page["/Contents"] = pikepdf.Stream(pdf, stream)
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _https_client() -> TestClient:
    return TestClient(
        create_app(),
        base_url="https://testserver",
        raise_server_exceptions=False,
    )


def test_session_cookie_flags_and_encryption_at_rest(
    isolated_fake_redis_session_manager: SessionManager,
) -> None:
    manager = isolated_fake_redis_session_manager
    client = _https_client()

    res = client.post(
        "/api/upload",
        files={"file": ("statement.pdf", _make_sample_pdf(), "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 200

    set_cookies = res.headers.get_list("set-cookie")
    session_cookie_header = next(
        h for h in set_cookies if h.startswith(f"{settings.session_cookie_name}=")
    )
    lowered = session_cookie_header.lower()
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=lax" in lowered

    session_id = client.cookies.get(settings.session_cookie_name)
    assert session_id is not None

    # Verify Redis payload is encrypted and does not contain plaintext.
    raw_redis_value = manager._redis.get(f"bsa:session:{session_id}")
    assert raw_redis_value is not None
    assert b"SBI" not in raw_redis_value
    assert b"csrf_token" not in raw_redis_value


def test_sliding_ttl_refreshes_on_activity_and_expires(
    isolated_fake_redis_session_manager: SessionManager,
) -> None:
    manager = isolated_fake_redis_session_manager
    client = _https_client()

    init_res = client.post("/api/session")
    assert init_res.status_code == 200
    session_id = client.cookies.get(settings.session_cookie_name)
    assert session_id is not None

    redis_key = f"bsa:session:{session_id}"
    # Simulate 10 minutes passing (300s remaining)
    manager._redis.expire(redis_key, 300)
    assert manager._redis.ttl(redis_key) <= 300

    # Activity on GET /api/session refreshes the 15-minute (900s) TTL
    status_res = client.get("/api/session")
    assert status_res.status_code == 200
    assert manager._redis.ttl(redis_key) > 800

    # Simulate 15-minute inactivity expiration
    manager._redis.delete(redis_key)
    expired_res = client.get("/api/session")
    assert expired_res.status_code == 401
    assert expired_res.json()["error"]["code"] == "SESSION_EXPIRED"


def test_csrf_protection_on_state_changing_requests() -> None:
    client = _https_client()
    init_res = client.post("/api/session")
    assert init_res.status_code == 200
    csrf_token = init_res.json()["csrf_token"]

    # DELETE without CSRF header -> 403
    del_missing = client.delete("/api/session")
    assert del_missing.status_code == 403
    assert del_missing.json()["error"]["code"] == "CSRF_INVALID"

    # DELETE with wrong CSRF header -> 403
    del_wrong = client.delete("/api/session", headers={"X-CSRF-Token": "wrong-token"})
    assert del_wrong.status_code == 403
    assert del_wrong.json()["error"]["code"] == "CSRF_INVALID"

    # Authenticated POST /api/upload without CSRF header -> 403
    upload_missing = client.post(
        "/api/upload",
        files={"file": ("statement.pdf", _make_sample_pdf(), "application/pdf")},
        data={"bank": "sbi"},
    )
    assert upload_missing.status_code == 403
    assert upload_missing.json()["error"]["code"] == "CSRF_INVALID"

    # Authenticated POST /api/upload with valid CSRF header -> 200
    upload_ok = client.post(
        "/api/upload",
        files={"file": ("statement.pdf", _make_sample_pdf(), "application/pdf")},
        data={"bank": "sbi"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert upload_ok.status_code == 200


def test_delete_now_purges_redis_vector_store_and_cookies(
    isolated_fake_redis_session_manager: SessionManager,
) -> None:
    manager = isolated_fake_redis_session_manager
    client = _https_client()

    upload_res = client.post(
        "/api/upload",
        files={"file": ("statement.pdf", _make_sample_pdf(), "application/pdf")},
        data={"bank": "sbi"},
    )
    assert upload_res.status_code == 200

    session_id = client.cookies.get(settings.session_cookie_name)
    csrf_token = client.cookies.get(settings.csrf_cookie_name)
    assert session_id is not None
    assert csrf_token is not None

    # Attach an in-memory vector store to verify it gets dropped on Delete Now
    manager.set_vector_store(session_id, {"chunks": ["tx1", "tx2"]})
    assert manager.get_vector_store(session_id) is not None

    del_res = client.delete("/api/session", headers={"X-CSRF-Token": csrf_token})
    assert del_res.status_code == 200
    assert del_res.json() == {"status": "deleted"}

    # Redis key and vector store must be gone immediately
    assert manager._redis.get(f"bsa:session:{session_id}") is None
    assert manager.get_vector_store(session_id) is None

    # Subsequent GET /api/session must fail
    after_res = client.get("/api/session")
    assert after_res.status_code == 401


def test_cross_session_isolation() -> None:
    client_a = _https_client()
    client_b = _https_client()

    # Session A uploads a statement
    res_a = client_a.post(
        "/api/upload",
        files={"file": ("statement.pdf", _make_sample_pdf(), "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res_a.status_code == 200

    # Session B initializes its own session
    res_b_init = client_b.post("/api/session")
    assert res_b_init.status_code == 200
    csrf_b = res_b_init.json()["csrf_token"]

    # Session B cannot see Session A's statement
    status_b = client_b.get("/api/session")
    assert status_b.status_code == 200
    assert status_b.json()["has_statement"] is False
    assert status_b.json()["bank"] is None

    # Session B deleting its own session does not affect Session A
    del_b = client_b.delete("/api/session", headers={"X-CSRF-Token": csrf_b})
    assert del_b.status_code == 200

    status_a = client_a.get("/api/session")
    assert status_a.status_code == 200
    assert status_a.json()["has_statement"] is True
    assert status_a.json()["bank"] == "SBI"

    # Session B trying to use Session A's cookie with Session B's CSRF token is blocked
    sid_a = client_a.cookies.get(settings.session_cookie_name)
    assert sid_a is not None
    client_b.cookies.set(settings.session_cookie_name, sid_a)
    forged_del = client_b.delete("/api/session", headers={"X-CSRF-Token": csrf_b})
    assert forged_del.status_code == 403
    assert forged_del.json()["error"]["code"] == "CSRF_INVALID"
