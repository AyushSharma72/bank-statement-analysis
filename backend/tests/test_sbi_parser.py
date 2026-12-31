import io
from datetime import date
from decimal import Decimal

import pikepdf
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models.statement import parse_indian_decimal
from app.parsers.sbi import SBIParser


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_table_pdf(
    pages_rows: list[list[list[str]]],
    *,
    header_lines_per_page: list[list[str]] | None = None,
    footer_lines_per_page: list[list[str]] | None = None,
) -> bytes:
    """
    Build a multi-page PDF with real vector gridlines so pdfplumber.extract_tables()
    parses each cell cleanly.
    """
    col_x = [30, 95, 160, 320, 390, 455, 520, 585]  # 7 columns
    row_height = 22
    table_top = 690

    pdf = pikepdf.Pdf.new()
    for page_idx, rows in enumerate(pages_rows):
        page = pdf.add_blank_page(page_size=(612, 792))
        page["/Resources"] = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(
                F1=pikepdf.Dictionary(
                    Type=pikepdf.Name.Font,
                    Subtype=pikepdf.Name.Type1,
                    BaseFont=pikepdf.Name.Helvetica,
                )
            )
        )

        cmds: list[str] = []

        # Header text above the table
        if header_lines_per_page and page_idx < len(header_lines_per_page):
            y = 755
            for line in header_lines_per_page[page_idx]:
                cmds.append(f"BT /F1 9 Tf 30 {y} Td ({_pdf_escape(line)}) Tj ET")
                y -= 14

        # Table gridlines & cell text
        num_rows = len(rows)
        table_bottom = table_top - num_rows * row_height

        # Horizontal lines
        for r in range(num_rows + 1):
            y = table_top - r * row_height
            cmds.append(f"{col_x[0]} {y} m {col_x[-1]} {y} l S")

        # Vertical lines
        for x in col_x:
            cmds.append(f"{x} {table_top} m {x} {table_bottom} l S")

        # Cell contents
        for r_idx, row in enumerate(rows):
            text_y = table_top - r_idx * row_height - 15
            for c_idx, val in enumerate(row):
                if val:
                    text_x = col_x[c_idx] + 3
                    cmds.append(f"BT /F1 7 Tf {text_x} {text_y} Td ({_pdf_escape(val)}) Tj ET")

        # Footer text below the table
        if footer_lines_per_page and page_idx < len(footer_lines_per_page):
            fy = 60
            for line in footer_lines_per_page[page_idx]:
                cmds.append(f"BT /F1 8 Tf 30 {fy} Td ({_pdf_escape(line)}) Tj ET")
                fy -= 12

        page["/Contents"] = pikepdf.Stream(pdf, "\n".join(cmds).encode("latin-1"))

    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _build_text_only_pdf(pages_lines: list[list[str]]) -> bytes:
    """Build a borderless text-only PDF (no gridlines)."""
    pdf = pikepdf.Pdf.new()
    for lines in pages_lines:
        page = pdf.add_blank_page(page_size=(612, 792))
        page["/Resources"] = pikepdf.Dictionary(
            Font=pikepdf.Dictionary(
                F1=pikepdf.Dictionary(
                    Type=pikepdf.Name.Font,
                    Subtype=pikepdf.Name.Type1,
                    BaseFont=pikepdf.Name.Helvetica,
                )
            )
        )
        cmds: list[str] = []
        y = 750
        for line in lines:
            cmds.append(f"BT /F1 9 Tf 30 {y} Td ({_pdf_escape(line)}) Tj ET")
            y -= 15
        page["/Contents"] = pikepdf.Stream(pdf, "\n".join(cmds).encode("latin-1"))

    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_parse_indian_decimal_variants() -> None:
    assert parse_indian_decimal("1,23,456.78") == Decimal("123456.78")
    assert parse_indian_decimal("45,000.00 Cr") == Decimal("45000.00")
    assert parse_indian_decimal("500.50 Dr") == Decimal("500.50")
    assert parse_indian_decimal("-") == Decimal("0.00")
    assert parse_indian_decimal("") == Decimal("0.00")
    assert parse_indian_decimal(None) == Decimal("0.00")
    with pytest.raises(ValueError):
        parse_indian_decimal("not-a-number")


def test_sbi_parser_multipage_table_with_multiline_narration() -> None:
    header = ["Txn Date", "Value Date", "Description", "Ref No.", "Debit", "Credit", "Balance"]
    page1_rows = [
        header,
        ["01 Oct 2026", "01 Oct 2026", "B/F", "", "", "", "1,25,000.00"],
        [
            "02 Oct 2026",
            "02 Oct 2026",
            "UPI/DR/123456/SWIGGY",
            "UPI123",
            "450.50",
            "-",
            "1,24,549.50",
        ],
        ["", "", "ORDER FOOD ONLINE", "", "", "", ""],
    ]
    page2_rows = [
        header,  # Repeated header on page 2
        [
            "05 Oct 2026",
            "05 Oct 2026",
            "NEFT SALARY ACME CORP",
            "NEFT99",
            "-",
            "1,00,000.00",
            "2,24,549.50",
        ],
        [
            "10 Oct 2026",
            "10 Oct 2026",
            "ATM WDL MUMBAI",
            "ATM01",
            "10,000.00",
            "",
            "2,14,549.50",
        ],
    ]

    pdf_bytes = _build_table_pdf(
        [page1_rows, page2_rows],
        header_lines_per_page=[
            [
                "State Bank of India - Savings Account Statement",
                "Account Statement from 01 Oct 2026 to 31 Oct 2026",
            ],
            ["State Bank of India - Savings Account Statement"],
        ],
        footer_lines_per_page=[
            ["Page 1 of 2"],
            ["Page 2 of 2", "**END OF STATEMENT**"],
        ],
    )

    parser = SBIParser()
    assert parser.can_parse("State Bank of India - Savings Account Statement")

    result = parser.parse(pdf_bytes)
    assert result.metadata.bank == "SBI"
    assert result.metadata.account_type == "Savings"
    assert result.metadata.period_start == date(2026, 10, 1)
    assert result.metadata.period_end == date(2026, 10, 31)
    assert result.opening_balance == Decimal("125000.00")
    assert result.closing_balance == Decimal("214549.50")
    assert len(result.transactions) == 3

    tx0 = result.transactions[0]
    assert tx0.txn_date == date(2026, 10, 2)
    assert tx0.narration == "UPI/DR/123456/SWIGGY ORDER FOOD ONLINE"
    assert tx0.debit == Decimal("450.50")
    assert tx0.credit == Decimal("0.00")
    assert tx0.balance == Decimal("124549.50")

    tx1 = result.transactions[1]
    assert tx1.debit == Decimal("0.00")
    assert tx1.credit == Decimal("100000.00")
    assert tx1.balance == Decimal("224549.50")

    tx2 = result.transactions[2]
    assert tx2.debit == Decimal("10000.00")
    assert tx2.credit == Decimal("0.00")
    assert tx2.balance == Decimal("214549.50")


def test_sbi_parser_text_fallback_current_account() -> None:
    pdf_bytes = _build_text_only_pdf(
        [
            [
                "STATE BANK OF INDIA",
                "Current Account Statement",
                "From 01/11/2026 to 30/11/2026",
                "Opening Balance: 50,000.00",
                "02/11/2026 02/11/2026 UPI PAYMENT AWS INDIA 12,500.00 - 37,500.00",
                "CLOUD HOSTING NOV",
                "15/11/2026 15/11/2026 CLIENT INVOICE NEFT - 75,000.00 1,12,500.00",
                "Closing Balance: 1,12,500.00",
                "Page 1 of 1",
            ]
        ]
    )

    result = SBIParser().parse(pdf_bytes)
    assert result.metadata.bank == "SBI"
    assert result.metadata.account_type == "Current"
    assert result.metadata.period_start == date(2026, 11, 1)
    assert result.metadata.period_end == date(2026, 11, 30)
    assert result.opening_balance == Decimal("50000.00")
    assert result.closing_balance == Decimal("112500.00")
    assert len(result.transactions) == 2
    assert result.transactions[0].narration == "UPI PAYMENT AWS INDIA CLOUD HOSTING NOV"
    assert result.transactions[0].debit == Decimal("12500.00")
    assert result.transactions[1].credit == Decimal("75000.00")


def test_upload_endpoint_returns_parsed_sbi_transaction_count() -> None:
    header = ["Txn Date", "Value Date", "Description", "Ref No.", "Debit", "Credit", "Balance"]
    rows = [
        header,
        ["02 Oct 2026", "02 Oct 2026", "UPI/ZOMATO", "REF1", "300.00", "-", "9,700.00"],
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
    assert body["status"] == "unlocked"
    assert body["page_count"] == 1
    assert body["was_encrypted"] is False
    assert body["bank"] == "SBI"
    assert body["transaction_count"] == 2
    assert body["reconciliation"]["status"] == "matched"


def test_upload_endpoint_explicit_sbi_without_header_text() -> None:
    header = ["Txn Date", "Value Date", "Description", "Ref No.", "Debit", "Credit", "Balance"]
    rows = [
        header,
        ["02 Oct 2026", "02 Oct 2026", "UPI/SWIGGY", "REF1", "250.00", "-", "9,750.00"],
    ]
    # No bank name text in header; relies on explicit bank="sbi" from dropdown
    pdf_bytes = _build_table_pdf([rows])

    client = TestClient(create_app(), raise_server_exceptions=False)
    res = client.post(
        "/api/upload",
        files={"file": ("statement.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 200
    assert res.json()["bank"] == "SBI"
    assert res.json()["transaction_count"] == 1


def test_upload_endpoint_hdfc_returns_not_supported_yet() -> None:
    pdf_bytes = _build_text_only_pdf([["HDFC Bank Statement"]])
    client = TestClient(create_app(), raise_server_exceptions=False)
    res = client.post(
        "/api/upload",
        files={"file": ("hdfc.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "hdfc"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "BANK_NOT_SUPPORTED_YET"


def test_upload_endpoint_requires_bank() -> None:
    pdf_bytes = _build_text_only_pdf([["State Bank of India"]])
    client = TestClient(create_app(), raise_server_exceptions=False)

    missing_res = client.post(
        "/api/upload",
        files={"file": ("sbi.pdf", pdf_bytes, "application/pdf")},
    )
    assert missing_res.status_code == 422
    assert missing_res.json()["error"]["code"] == "VALIDATION_ERROR"

    blank_res = client.post(
        "/api/upload",
        files={"file": ("sbi.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "   "},
    )
    assert blank_res.status_code == 422
    assert blank_res.json()["error"]["code"] == "BANK_REQUIRED"
