import io
import re
from datetime import date, datetime
from decimal import Decimal

import pdfplumber

from app.models.statement import (
    StatementData,
    StatementMetadata,
    Transaction,
    parse_indian_decimal,
)

_DATE_FORMATS = ("%d %b %Y", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y")

_DATE_TOKEN_RE = re.compile(
    r"\b(\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|\d{1,2}[-/][A-Za-z]{3}[-/]\d{4}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})\b"
)
_PERIOD_RE = re.compile(
    r"(?:from|period)\s*[:\-]?\s*"
    r"(\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})"
    r"\s+(?:to|-)\s+"
    r"(\d{1,2}\s+[A-Za-z]{3}\s+\d{4}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})",
    re.IGNORECASE,
)
_OPENING_BAL_RE = re.compile(
    r"(?:opening\s+balance|brought\s+forward|b/f)\s*[:\-]?\s*"
    r"(?:₹|Rs\.?|INR)?\s*([\d,]+\.\d{2}(?:[ \t]*(?:CR|DR))?)",
    re.IGNORECASE,
)
_CLOSING_BAL_RE = re.compile(
    r"(?:closing\s+balance|balance\s+as\s+on\s+[^:]+)\s*[:\-]?\s*"
    r"(?:₹|Rs\.?|INR)?\s*([\d,]+\.\d{2}(?:[ \t]*(?:CR|DR))?)",
    re.IGNORECASE,
)
_NOISE_LINE_RE = re.compile(
    r"^(?:"
    r"page\s+\d+(?:\s+of\s+\d+)?|"
    r"this\s+is\s+a\s+computer\s+generated|"
    r"\*\*+\s*end\s+of\s+statement|"
    r"txn\s+date\s+value\s+date|"
    r"date\s+narration|date\s+particulars|"
    r"state\s+bank\s+of\s+india|"
    r"account\s+statement|"
    r"opening\s+balance\s*:|"
    r"closing\s+balance\s*:|"
    r"branch\s*:|ifsc\s*:|micr\s*:|cif\s*:|account\s+no"
    r")",
    re.IGNORECASE,
)
_TRAILING_AMOUNTS_RE = re.compile(
    r"(?:^|\s)([\d,]+\.\d{2}(?:\s*(?:CR|DR))?|-)\s+([\d,]+\.\d{2}(?:\s*(?:CR|DR))?|-)\s+([\d,]+\.\d{2}(?:\s*(?:CR|DR))?)\s*$",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    cleaned = _WHITESPACE_RE.sub(" ", raw.strip())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    return _WHITESPACE_RE.sub(" ", raw).strip()


def _map_header_columns(row: list[str | None]) -> dict[str, int] | None:
    """Identify column indices from a table header row."""
    mapping: dict[str, int] = {}
    for idx, cell in enumerate(row):
        label = _clean_text(cell).lower()
        if not label:
            continue
        if "txn" in label and "date" in label:
            mapping["txn_date"] = idx
        elif label in {"date", "post date", "tran date"} and "txn_date" not in mapping:
            mapping["txn_date"] = idx
        elif "value" in label and "date" in label:
            mapping["value_date"] = idx
        elif any(k in label for k in ("description", "narration", "particulars", "details")):
            mapping["narration"] = idx
        elif any(k in label for k in ("ref", "chq", "cheque")):
            mapping["ref_no"] = idx
        elif any(k in label for k in ("debit", "withdrawal", "dr")):
            mapping["debit"] = idx
        elif any(k in label for k in ("credit", "deposit", "cr")):
            mapping["credit"] = idx
        elif "balance" in label:
            mapping["balance"] = idx

    if "txn_date" in mapping and "balance" in mapping and "narration" in mapping:
        return mapping
    return None


class SBIParser:
    """Parser for text-based SBI savings and current account statements."""

    bank_name = "SBI"

    def can_parse(self, first_page_text: str) -> bool:
        lowered = first_page_text.lower()
        return "state bank of india" in lowered or "sbi" in lowered or "sbin0" in lowered

    def parse(self, pdf_bytes: bytes) -> StatementData:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            pages_text = [(page.extract_text() or "") for page in pdf.pages]
            full_header_text = "\n".join(pages_text[:2])

            metadata = self._extract_metadata(full_header_text)
            opening_balance, closing_balance = self._extract_summary_balances(pages_text)

            transactions, table_opening = self._extract_from_tables(pdf)
            if opening_balance is None and table_opening is not None:
                opening_balance = table_opening

            if not transactions:
                transactions, text_opening = self._extract_from_text(pages_text)
                if opening_balance is None and text_opening is not None:
                    opening_balance = text_opening

            if closing_balance is None and transactions:
                closing_balance = transactions[-1].balance

            return StatementData(
                metadata=metadata,
                opening_balance=opening_balance,
                closing_balance=closing_balance,
                transactions=transactions,
            )

    def _extract_metadata(self, header_text: str) -> StatementMetadata:
        lowered = header_text.lower()
        account_type: str | None = None
        if "current account" in lowered or "account type : current" in lowered:
            account_type = "Current"
        elif "savings" in lowered:
            account_type = "Savings"

        period_start: date | None = None
        period_end: date | None = None
        period_match = _PERIOD_RE.search(header_text)
        if period_match:
            period_start = _parse_date(period_match.group(1))
            period_end = _parse_date(period_match.group(2))

        return StatementMetadata(
            bank=self.bank_name,
            account_type=account_type,
            period_start=period_start,
            period_end=period_end,
        )

    def _extract_summary_balances(
        self, pages_text: list[str]
    ) -> tuple[Decimal | None, Decimal | None]:
        opening: Decimal | None = None
        closing: Decimal | None = None

        if pages_text:
            open_match = _OPENING_BAL_RE.search(pages_text[0])
            if open_match:
                try:
                    opening = parse_indian_decimal(open_match.group(1))
                except ValueError:
                    opening = None

            for text in reversed(pages_text):
                close_match = _CLOSING_BAL_RE.search(text)
                if close_match:
                    try:
                        closing = parse_indian_decimal(close_match.group(1))
                        break
                    except ValueError:
                        continue

        return opening, closing

    def _extract_from_tables(
        self, pdf: pdfplumber.PDF
    ) -> tuple[list[Transaction], Decimal | None]:
        transactions: list[Transaction] = []
        col_map: dict[str, int] | None = None
        opening_balance: Decimal | None = None

        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                for raw_row in table:
                    if not raw_row or all(not _clean_text(c) for c in raw_row):
                        continue

                    maybe_header = _map_header_columns(raw_row)
                    if maybe_header is not None:
                        col_map = maybe_header
                        continue

                    if col_map is None:
                        continue

                    txn_date_str = _cell(raw_row, col_map.get("txn_date"))
                    narration_str = _cell(raw_row, col_map.get("narration"))
                    bal_str = _cell(raw_row, col_map.get("balance"))

                    if _NOISE_LINE_RE.match(txn_date_str) or _NOISE_LINE_RE.match(narration_str):
                        continue

                    # Handle Brought Forward / Opening Balance row inside table
                    if narration_str.upper() in {"B/F", "BROUGHT FORWARD", "OPENING BALANCE"}:
                        if bal_str and opening_balance is None:
                            opening_balance = parse_indian_decimal(bal_str)
                        continue

                    parsed_date = _parse_date(txn_date_str)
                    if parsed_date is not None and bal_str:
                        value_date = _parse_date(_cell(raw_row, col_map.get("value_date")))
                        ref_no = _cell(raw_row, col_map.get("ref_no")) or None
                        debit = parse_indian_decimal(_cell(raw_row, col_map.get("debit")))
                        credit = parse_indian_decimal(_cell(raw_row, col_map.get("credit")))
                        balance = parse_indian_decimal(bal_str)

                        transactions.append(
                            Transaction(
                                txn_date=parsed_date,
                                value_date=value_date,
                                narration=narration_str,
                                ref_no=ref_no,
                                debit=debit,
                                credit=credit,
                                balance=balance,
                            )
                        )
                    elif not txn_date_str and narration_str and transactions:
                        # Multi-line narration continuation row
                        prev = transactions[-1]
                        combined = _clean_text(f"{prev.narration} {narration_str}")
                        transactions[-1] = prev.model_copy(update={"narration": combined})

        return transactions, opening_balance

    def _extract_from_text(
        self, pages_text: list[str]
    ) -> tuple[list[Transaction], Decimal | None]:
        transactions: list[Transaction] = []
        opening_balance: Decimal | None = None

        for page_text in pages_text:
            for raw_line in page_text.splitlines():
                line = _clean_text(raw_line)
                if not line or _NOISE_LINE_RE.match(line):
                    continue

                if line.upper().startswith(("B/F ", "BROUGHT FORWARD ", "OPENING BALANCE ")):
                    amt_match = re.search(r"([\d,]+\.\d{2})\s*$", line)
                    if amt_match and opening_balance is None:
                        opening_balance = parse_indian_decimal(amt_match.group(1))
                    continue

                date_match = _DATE_TOKEN_RE.match(line)
                amounts_match = _TRAILING_AMOUNTS_RE.search(line)

                if date_match and amounts_match:
                    txn_date = _parse_date(date_match.group(1))
                    if txn_date is None:
                        continue

                    rest = line[date_match.end() : amounts_match.start()].strip()
                    value_date: date | None = None
                    val_match = _DATE_TOKEN_RE.match(rest)
                    if val_match:
                        value_date = _parse_date(val_match.group(1))
                        rest = rest[val_match.end() :].strip()

                    debit = parse_indian_decimal(amounts_match.group(1))
                    credit = parse_indian_decimal(amounts_match.group(2))
                    balance = parse_indian_decimal(amounts_match.group(3))

                    transactions.append(
                        Transaction(
                            txn_date=txn_date,
                            value_date=value_date,
                            narration=rest,
                            debit=debit,
                            credit=credit,
                            balance=balance,
                        )
                    )
                elif transactions and not date_match:
                    prev = transactions[-1]
                    combined = _clean_text(f"{prev.narration} {line}")
                    transactions[-1] = prev.model_copy(update={"narration": combined})

        return transactions, opening_balance


def _cell(row: list[str | None], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return _clean_text(row[idx])
