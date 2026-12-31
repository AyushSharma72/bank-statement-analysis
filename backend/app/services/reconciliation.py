from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel
from app.models.statement import Transaction


class ReconciliationMismatch(BaseModel):
    """Details of the first row or summary balance that failed reconciliation."""
    row_index: int
    reason: Literal["row_balance_mismatch", "closing_balance_mismatch", "empty_statement"]
    expected_balance: Decimal
    actual_balance: Decimal
    txn_date: date | None = None
    debit: Decimal | None = None
    credit: Decimal | None = None


class ReconciliationReport(BaseModel):
    """Exact Decimal reconciliation summary for a parsed statement."""
    status: Literal["matched", "mismatch"]
    total_debits: Decimal
    total_credits: Decimal
    transaction_count: int
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    mismatch: ReconciliationMismatch | None = None


def reconcile_statement(
    transactions: list[Transaction],
    opening_balance: Decimal | None = None,
    closing_balance: Decimal | None = None,
) -> ReconciliationReport:
    """
    Verify row-by-row that `prev_balance - debit + credit == row.balance`
    using exact Python Decimal arithmetic, and verify the final closing balance.
    """
    zero = Decimal("0.00")

    if not transactions:
        return ReconciliationReport(
            status="mismatch",
            total_debits=zero,
            total_credits=zero,
            transaction_count=0,
            opening_balance=opening_balance,
            closing_balance=closing_balance,
            mismatch=ReconciliationMismatch(
                row_index=-1,
                reason="empty_statement",
                expected_balance=zero,
                actual_balance=zero,
            ),
        )

    total_debits = sum((tx.debit for tx in transactions), zero)
    total_credits = sum((tx.credit for tx in transactions), zero)

    if opening_balance is not None:
        prev_balance = opening_balance
    else:
        first = transactions[0]
        prev_balance = first.balance + first.debit - first.credit

    for idx, tx in enumerate(transactions):
        expected = prev_balance - tx.debit + tx.credit
        if expected != tx.balance:
            return ReconciliationReport(
                status="mismatch",
                total_debits=total_debits,
                total_credits=total_credits,
                transaction_count=len(transactions),
                opening_balance=opening_balance,
                closing_balance=closing_balance,
                mismatch=ReconciliationMismatch(
                    row_index=idx,
                    reason="row_balance_mismatch",
                    expected_balance=expected,
                    actual_balance=tx.balance,
                    txn_date=tx.txn_date,
                    debit=tx.debit,
                    credit=tx.credit,
                ),
            )
        prev_balance = tx.balance

    final_balance = transactions[-1].balance
    if closing_balance is not None and final_balance != closing_balance:
        return ReconciliationReport(
            status="mismatch",
            total_debits=total_debits,
            total_credits=total_credits,
            transaction_count=len(transactions),
            opening_balance=opening_balance,
            closing_balance=closing_balance,
            mismatch=ReconciliationMismatch(
                row_index=len(transactions) - 1,
                reason="closing_balance_mismatch",
                expected_balance=final_balance,
                actual_balance=closing_balance,
                txn_date=transactions[-1].txn_date,
            ),
        )

    return ReconciliationReport(
        status="matched",
        total_debits=total_debits,
        total_credits=total_credits,
        transaction_count=len(transactions),
        opening_balance=opening_balance,
        closing_balance=closing_balance,
    )
