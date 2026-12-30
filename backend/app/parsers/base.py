from typing import Protocol

from app.models.statement import StatementData


class BankParser(Protocol):
    """Interface that every bank statement parser (SBI, HDFC, etc.) must implement."""

    bank_name: str

    def can_parse(self, first_page_text: str) -> bool:
        """Return True if this parser recognizes the statement format."""
        ...

    def parse(self, pdf_bytes: bytes) -> StatementData:
        """Extract metadata and all transaction rows from unlocked PDF bytes."""
        ...
