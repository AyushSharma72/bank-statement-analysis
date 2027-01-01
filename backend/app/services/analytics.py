from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel

from app.models.statement import StatementData, Transaction
from app.services.reconciliation import ReconciliationReport

ALLOWED_CATEGORIES: tuple[str, ...] = (
    "Food & Dining",
    "Groceries",
    "Utilities & Bills",
    "Travel & Fuel",
    "Shopping",
    "Health & Medical",
    "Entertainment",
    "Transfers",
    "Rent",
    "ATM/Cash",
    "Salary/Income",
    "Fees/Interest",
    "Uncategorised",
)

_ZERO = Decimal("0.00")
_HUNDRED = Decimal("100.00")


class MonthlySummary(BaseModel):
    """Exact Decimal totals for a single calendar month (YYYY-MM)."""

    month: str
    income: Decimal
    spend: Decimal
    net_savings: Decimal
    transaction_count: int


class CategorySummary(BaseModel):
    """Exact Decimal totals and spend share for a category."""

    category: str
    total_spend: Decimal
    total_income: Decimal
    transaction_count: int
    spend_percentage: Decimal


class StatementSummaryResponse(BaseModel):
    """Deterministic analytics summary for the current session statement."""

    bank: str | None = None
    total_income: Decimal
    total_spend: Decimal
    net_savings: Decimal
    transaction_count: int
    months: list[MonthlySummary]
    categories: list[CategorySummary]
    available_months: list[str]
    available_categories: list[str]
    reconciliation: ReconciliationReport | None = None


class TransactionItem(BaseModel):
    """Single transaction row exposed to the UI with its session index ID."""
    id: int
    txn_date: date
    value_date: date | None = None
    narration: str
    masked_narration: str | None = None
    debit: Decimal
    credit: Decimal
    balance: Decimal
    category: str


class TransactionsResponse(BaseModel):
    """Filtered transaction list response."""
    transactions: list[TransactionItem]
    total_count: int
    filtered_count: int


def compute_summary(
    statement: StatementData,
    reconciliation: ReconciliationReport | None = None,
) -> StatementSummaryResponse:
    """Compute month-by-month and category totals strictly using Python Decimal."""
    total_income = _ZERO
    total_spend = _ZERO

    monthly_buckets: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"income": _ZERO, "spend": _ZERO, "count": 0}
    )
    category_buckets: dict[str, dict[str, Decimal | int]] = defaultdict(
        lambda: {"spend": _ZERO, "income": _ZERO, "count": 0}
    )

    for tx in statement.transactions:
        month_key = tx.txn_date.strftime("%Y-%m")
        total_income += tx.credit
        total_spend += tx.debit

        m_bucket = monthly_buckets[month_key]
        m_bucket["income"] = Decimal(m_bucket["income"]) + tx.credit
        m_bucket["spend"] = Decimal(m_bucket["spend"]) + tx.debit
        m_bucket["count"] = int(m_bucket["count"]) + 1

        c_bucket = category_buckets[tx.category]
        c_bucket["spend"] = Decimal(c_bucket["spend"]) + tx.debit
        c_bucket["income"] = Decimal(c_bucket["income"]) + tx.credit
        c_bucket["count"] = int(c_bucket["count"]) + 1

    months = [
        MonthlySummary(
            month=m_key,
            income=Decimal(vals["income"]),
            spend=Decimal(vals["spend"]),
            net_savings=Decimal(vals["income"]) - Decimal(vals["spend"]),
            transaction_count=int(vals["count"]),
        )
        for m_key, vals in sorted(monthly_buckets.items())
    ]

    categories: list[CategorySummary] = []
    for cat_name, vals in category_buckets.items():
        cat_spend = Decimal(vals["spend"])
        cat_income = Decimal(vals["income"])
        pct = (
            ((cat_spend / total_spend) * _HUNDRED).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if total_spend > _ZERO
            else _ZERO
        )
        categories.append(
            CategorySummary(
                category=cat_name,
                total_spend=cat_spend,
                total_income=cat_income,
                transaction_count=int(vals["count"]),
                spend_percentage=pct,
            )
        )

    categories.sort(key=lambda c: (-c.total_spend, -c.total_income, c.category))

    return StatementSummaryResponse(
        bank=statement.metadata.bank,
        total_income=total_income,
        total_spend=total_spend,
        net_savings=total_income - total_spend,
        transaction_count=len(statement.transactions),
        months=months,
        categories=categories,
        available_months=[m.month for m in months],
        available_categories=sorted(category_buckets.keys()),
        reconciliation=reconciliation,
    )


def to_transaction_item(idx: int, tx: Transaction) -> TransactionItem:
    return TransactionItem(
        id=idx,
        txn_date=tx.txn_date,
        value_date=tx.value_date,
        narration=tx.narration,
        masked_narration=tx.masked_narration,
        debit=tx.debit,
        credit=tx.credit,
        balance=tx.balance,
        category=tx.category,
    )


def filter_transactions(
    transactions: list[Transaction],
    *,
    month: str | None = None,
    category: str | None = None,
    tx_type: Literal["debit", "credit"] | None = None,
    search: str | None = None,
) -> list[TransactionItem]:
    """Filter transactions deterministically by month, category, type, and search text."""
    norm_month = month.strip() if month else None
    norm_cat = category.strip().lower() if category else None
    norm_search = search.strip().lower() if search else None

    results: list[TransactionItem] = []
    for idx, tx in enumerate(transactions):
        if norm_month and tx.txn_date.strftime("%Y-%m") != norm_month:
            continue
        if norm_cat and tx.category.lower() != norm_cat:
            continue
        if tx_type == "debit" and tx.debit <= _ZERO:
            continue
        if tx_type == "credit" and tx.credit <= _ZERO:
            continue
        if norm_search:
            haystack = f"{tx.narration} {tx.masked_narration or ''} {tx.category}".lower()
            if norm_search not in haystack:
                continue
        results.append(to_transaction_item(idx, tx))

    return results
