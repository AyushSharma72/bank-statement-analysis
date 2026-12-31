from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import create_app
from app.models.statement import Transaction
from app.services.reconciliation import reconcile_statement
from tests.test_sbi_parser import _build_table_pdf


def _tx(
    day: int,
    debit: str = "0.00",
    credit: str = "0.00",
    balance: str = "0.00",
) -> Transaction:
    return Transaction(
        txn_date=date(2026, 10, day),
        narration=f"TXN DAY {day}",
        debit=Decimal(debit),
        credit=Decimal(credit),
        balance=Decimal(balance),
    )


def test_reconcile_valid_statement_matches() -> None:
    txs = [
        _tx(1, debit="450.50", balance="9549.50"),
        _tx(2, credit="2000.00", balance="11549.50"),
        _tx(3, debit="1549.50", balance="10000.00"),
    ]
    report = reconcile_statement(
        txs,
        opening_balance=Decimal("10000.00"),
        closing_balance=Decimal("10000.00"),
    )
    assert report.status == "matched"
    assert report.total_debits == Decimal("2000.00")
    assert report.total_credits == Decimal("2000.00")
    assert report.transaction_count == 3
    assert report.mismatch is None


def test_reconcile_without_explicit_opening_balance_matches() -> None:
    txs = [
        _tx(1, debit="100.00", balance="900.00"),
        _tx(2, credit="50.00", balance="950.00"),
    ]
    report = reconcile_statement(txs)
    assert report.status == "matched"
    assert report.total_debits == Decimal("100.00")
    assert report.total_credits == Decimal("50.00")


def test_reconcile_catches_one_paisa_discrepancy() -> None:
    txs = [
        _tx(1, debit="100.00", balance="900.00"),
        _tx(2, debit="50.00", balance="850.01"),  # Off by +1 paisa
        _tx(3, credit="100.00", balance="950.01"),
    ]
    report = reconcile_statement(txs, opening_balance=Decimal("1000.00"))
    assert report.status == "mismatch"
    assert report.mismatch is not None
    assert report.mismatch.row_index == 1
    assert report.mismatch.reason == "row_balance_mismatch"
    assert report.mismatch.expected_balance == Decimal("850.00")
    assert report.mismatch.actual_balance == Decimal("850.01")


def test_reconcile_catches_missing_row() -> None:
    # Missing row between day 1 (900.00) and day 3 (700.00)
    txs = [
        _tx(1, debit="100.00", balance="900.00"),
        _tx(3, debit="50.00", balance="700.00"),
    ]
    report = reconcile_statement(txs, opening_balance=Decimal("1000.00"))
    assert report.status == "mismatch"
    assert report.mismatch is not None
    assert report.mismatch.row_index == 1
    assert report.mismatch.expected_balance == Decimal("850.00")
    assert report.mismatch.actual_balance == Decimal("700.00")


def test_reconcile_catches_swapped_debit_and_credit() -> None:
    # Swapped: 200 should be credit (1200.00), but parsed as debit while balance is 1200.00
    txs = [
        _tx(1, debit="200.00", credit="0.00", balance="1200.00"),
    ]
    report = reconcile_statement(txs, opening_balance=Decimal("1000.00"))
    assert report.status == "mismatch"
    assert report.mismatch is not None
    assert report.mismatch.row_index == 0
    assert report.mismatch.expected_balance == Decimal("800.00")
    assert report.mismatch.actual_balance == Decimal("1200.00")


def test_reconcile_catches_closing_balance_mismatch() -> None:
    txs = [_tx(1, debit="100.00", balance="900.00")]
    report = reconcile_statement(
        txs,
        opening_balance=Decimal("1000.00"),
        closing_balance=Decimal("950.00"),
    )
    assert report.status == "mismatch"
    assert report.mismatch is not None
    assert report.mismatch.reason == "closing_balance_mismatch"
    assert report.mismatch.expected_balance == Decimal("900.00")
    assert report.mismatch.actual_balance == Decimal("950.00")


def test_reconcile_empty_statement() -> None:
    report = reconcile_statement([])
    assert report.status == "mismatch"
    assert report.mismatch is not None
    assert report.mismatch.reason == "empty_statement"


def test_upload_endpoint_includes_reconciliation_report() -> None:
    header = ["Txn Date", "Value Date", "Description", "Ref No.", "Debit", "Credit", "Balance"]
    rows = [
        header,
        ["01 Oct 2026", "01 Oct 2026", "B/F", "", "", "", "10,000.00"],
        ["02 Oct 2026", "02 Oct 2026", "UPI/SWIGGY", "REF1", "300.00", "-", "9,700.00"],
        ["03 Oct 2026", "03 Oct 2026", "INTEREST CREDIT", "INT1", "-", "50.00", "9,750.00"],
    ]
    pdf_bytes = _build_table_pdf(
        [rows],
        header_lines_per_page=[["State Bank of India - Savings Account Statement"]],
    )

    client = TestClient(create_app(), raise_server_exceptions=False)
    res = client.post(
        "/api/upload",
        files={"file": ("sbi.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["reconciliation"]["status"] == "matched"
    assert body["reconciliation"]["total_debits"] == "300.00"
    assert body["reconciliation"]["total_credits"] == "50.00"
