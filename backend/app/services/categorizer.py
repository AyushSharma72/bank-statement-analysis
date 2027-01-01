import re

from app.models.statement import Transaction
from app.services.pii_masking import mask_transaction

_ATM_RE = re.compile(r"\bATM\s+(?:WDL|CASH)\b|\bWDL\s+ATM\b", re.IGNORECASE)
_TRANSFER_RE = re.compile(
    r"\bFIRDFTFRREF\b|\bOF\s+\[PERSON\]|\b(?:TO|BY)\s+TRANSFER\b",
    re.IGNORECASE,
)
_SALARY_RE = re.compile(r"\bSALARY\b", re.IGNORECASE)
_FEES_INTEREST_RE = re.compile(
    r"\bINT\.?\s*PD\b|\bCREDIT\s+INTEREST\b|\bSMS\s+CHRG\b|\bDEBIT\s+CARD\s+AMC\b|\bMIN\s+BAL\s+CHRG\b",
    re.IGNORECASE,
)


def categorize_bank_system_row(tx: Transaction) -> str:
    """
    Assign a deterministic category only for unambiguous bank-system rows.
    Merchant and UPI rows are left as 'Uncategorised' for Gemini.
    """
    text = tx.masked_narration if tx.masked_narration is not None else tx.narration

    if _SALARY_RE.search(text):
        return "Salary/Income"
    if _ATM_RE.search(text):
        return "ATM/Cash"
    if _FEES_INTEREST_RE.search(text):
        return "Fees/Interest"
    if _TRANSFER_RE.search(text):
        return "Transfers"

    return "Uncategorised"


def mask_and_categorize_transactions(
    transactions: list[Transaction],
) -> list[Transaction]:
    """Mask PII and apply deterministic bank-system category rules to all rows."""
    result: list[Transaction] = []
    for tx in transactions:
        masked_tx = mask_transaction(tx)
        category = categorize_bank_system_row(masked_tx)
        result.append(masked_tx.model_copy(update={"category": category}))
    return result
