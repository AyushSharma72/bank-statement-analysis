from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel

from app.core.errors import AppError
from app.services.analytics import (
    ALLOWED_CATEGORIES,
    StatementSummaryResponse,
    TransactionItem,
    TransactionsResponse,
    compute_summary,
    filter_transactions,
    to_transaction_item,
)
from app.services.session import get_session_manager, require_session, set_session_cookies

router = APIRouter(prefix="/api", tags=["analytics"])


class CategoryUpdateRequest(BaseModel):
    """Payload for manually overriding a transaction's category."""

    category: str


@router.get("/summary", response_model=StatementSummaryResponse)
async def get_summary(request: Request, response: Response) -> StatementSummaryResponse:
    """Return deterministic monthly and category summaries for the active session."""
    session = require_session(request, verify_csrf=False)
    if session.statement is None:
        raise AppError(
            code="NO_STATEMENT",
            message="No bank statement uploaded in the current session.",
            status_code=404,
        )

    set_session_cookies(response, session)
    return compute_summary(session.statement, session.reconciliation)


@router.get("/transactions", response_model=TransactionsResponse)
async def get_transactions(
    request: Request,
    response: Response,
    month: str | None = Query(default=None),
    category: str | None = Query(default=None),
    type: Literal["debit", "credit"] | None = Query(default=None),
    search: str | None = Query(default=None),
) -> TransactionsResponse:
    """Return filtered transactions for the active session."""
    session = require_session(request, verify_csrf=False)
    if session.statement is None:
        raise AppError(
            code="NO_STATEMENT",
            message="No bank statement uploaded in the current session.",
            status_code=404,
        )

    set_session_cookies(response, session)
    all_tx = session.statement.transactions
    filtered = filter_transactions(
        all_tx,
        month=month,
        category=category,
        tx_type=type,
        search=search,
    )
    return TransactionsResponse(
        transactions=filtered,
        total_count=len(all_tx),
        filtered_count=len(filtered),
    )


@router.patch("/transactions/{transaction_id}", response_model=TransactionItem)
async def update_transaction_category(
    transaction_id: int,
    payload: CategoryUpdateRequest,
    request: Request,
    response: Response,
) -> TransactionItem:
    """Manually override a single transaction's category in the active session."""
    session = require_session(request, verify_csrf=True)
    if session.statement is None:
        raise AppError(
            code="NO_STATEMENT",
            message="No bank statement uploaded in the current session.",
            status_code=404,
        )

    txs = session.statement.transactions
    if transaction_id < 0 or transaction_id >= len(txs):
        raise AppError(
            code="TRANSACTION_NOT_FOUND",
            message="Transaction not found in the current statement.",
            status_code=404,
        )

    if payload.category not in ALLOWED_CATEGORIES:
        raise AppError(
            code="INVALID_CATEGORY",
            message=f"Category must be one of: {', '.join(ALLOWED_CATEGORIES)}.",
            status_code=422,
        )

    updated = txs[transaction_id].model_copy(update={"category": payload.category})
    txs[transaction_id] = updated

    manager = get_session_manager()
    manager.save_session(session)
    set_session_cookies(response, session)
    return to_transaction_item(transaction_id, updated)
