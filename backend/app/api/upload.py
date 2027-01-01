from typing import Annotated

from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from pydantic import BaseModel

from app.core.config import settings
from app.core.errors import AppError
from app.parsers.registry import parse_statement_pdf
from app.services.categorizer import mask_and_categorize_transactions
from app.services.pdf_unlock import validate_and_unlock_pdf
from app.services.reconciliation import ReconciliationReport, reconcile_statement
from app.services.session import (
    get_session_manager,
    require_session,
    set_session_cookies,
)

router = APIRouter(prefix="/api", tags=["upload"])

_CHUNK_SIZE = 256 * 1024  # 256 KB


class UploadResponse(BaseModel):
    """Sanitized response returned after PDF validation, unlock, and parsing."""
    status: str
    page_count: int
    was_encrypted: bool
    bank: str | None = None
    transaction_count: int = 0
    reconciliation: ReconciliationReport | None = None


async def _read_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an UploadFile in chunks, aborting early if max_bytes is exceeded."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            limit_mb = round(max_bytes / (1024 * 1024), 1)
            raise AppError(
                code="FILE_TOO_LARGE",
                message=f"File exceeds the {limit_mb} MB upload limit.",
                status_code=413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/upload", response_model=UploadResponse)
async def upload_statement(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File()],
    bank: Annotated[str, Form()],
    password: Annotated[str | None, Form()] = None,
) -> UploadResponse:
    """Accept a bank statement PDF, validate limits, unlock if needed, and store in session."""
    manager = get_session_manager()
    has_cookie = settings.session_cookie_name in request.cookies
    session = (
        require_session(request, verify_csrf=True)
        if has_cookie
        else manager.create_session()
    )

    try:
        raw_bytes = await _read_bounded(file, settings.max_upload_bytes)
    finally:
        await file.close()

    result = validate_and_unlock_pdf(
        raw_bytes=raw_bytes,
        content_type=file.content_type,
        password=password,
        max_bytes=settings.max_upload_bytes,
        max_pages=settings.max_pdf_pages,
    )

    statement = parse_statement_pdf(result.unlocked_bytes, bank=bank)
    if statement and statement.transactions:
        statement.transactions = mask_and_categorize_transactions(statement.transactions)

    reconciliation = (
        reconcile_statement(
            transactions=statement.transactions,
            opening_balance=statement.opening_balance,
            closing_balance=statement.closing_balance,
        )
        if statement and statement.transactions
        else None
    )

    session.statement = statement
    session.reconciliation = reconciliation
    manager.drop_vector_store(session.session_id)
    manager.save_session(session)
    set_session_cookies(response, session)

    return UploadResponse(
        status="unlocked",
        page_count=result.page_count,
        was_encrypted=result.was_encrypted,
        bank=statement.metadata.bank if statement else None,
        transaction_count=len(statement.transactions) if statement else 0,
        reconciliation=reconciliation,
    )
