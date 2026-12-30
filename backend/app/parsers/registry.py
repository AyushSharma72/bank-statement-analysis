from app.core.errors import AppError
from app.models.statement import StatementData
from app.parsers.base import BankParser
from app.parsers.sbi import SBIParser

_PARSERS: list[BankParser] = [SBIParser()]
_PARSERS_BY_BANK: dict[str, BankParser] = {p.bank_name.lower(): p for p in _PARSERS}


def parse_statement_pdf(pdf_bytes: bytes, bank: str) -> StatementData:
    """Parse an unlocked PDF using the required selected bank parser."""
    normalized = bank.strip().lower()
    if not normalized:
        raise AppError(
            code="BANK_REQUIRED",
            message="Please select a bank (SBI or HDFC).",
            status_code=422,
        )

    if normalized == "hdfc" and "hdfc" not in _PARSERS_BY_BANK:
        raise AppError(
            code="BANK_NOT_SUPPORTED_YET",
            message="HDFC Bank parser is not enabled yet. Please select SBI for now.",
            status_code=422,
        )

    parser = _PARSERS_BY_BANK.get(normalized)
    if parser is None:
        raise AppError(
            code="UNSUPPORTED_BANK",
            message="Unsupported bank selected. Choose SBI or HDFC.",
            status_code=422,
        )

    return parser.parse(pdf_bytes)
