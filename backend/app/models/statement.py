import re
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, Field

_AMOUNT_CLEAN_RE = re.compile(r"[,\s]")
_CR_DR_SUFFIX_RE = re.compile(r"\s*(CR|DR)\.?$", re.IGNORECASE)


def parse_indian_decimal(raw: str | None, default: Decimal = Decimal("0.00")) -> Decimal:
    """
    Parse an Indian-formatted currency string (e.g. '1,23,456.78' or '45,000.00 Cr')
    into an exact Python Decimal. Returns `default` for empty or dash-only cells.
    """
    if raw is None:
        return default

    cleaned = raw.strip()
    if not cleaned or cleaned in {"-", "--", "NIL", "nil"}:
        return default

    cleaned = _CR_DR_SUFFIX_RE.sub("", cleaned)
    cleaned = cleaned.replace("INR", "").replace("Rs.", "").replace("Rs", "").replace("₹", "")
    cleaned = _AMOUNT_CLEAN_RE.sub("", cleaned)

    if not cleaned:
        return default

    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary amount: {raw!r}") from exc


class Transaction(BaseModel):
    """Normalized single bank statement transaction."""
    txn_date: date
    value_date: date | None = None
    narration: str
    masked_narration: str | None = None
    ref_no: str | None = None
    debit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    credit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    balance: Decimal
    category: str = "Uncategorised"


class StatementMetadata(BaseModel):
    """Non-sensitive or masked metadata extracted from a statement header."""
    bank: str
    account_type: str | None = None
    period_start: date | None = None
    period_end: date | None = None


class StatementData(BaseModel):
    """Normalized output produced by any BankParser implementation."""
    metadata: StatementMetadata
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    transactions: list[Transaction] = Field(default_factory=list)
