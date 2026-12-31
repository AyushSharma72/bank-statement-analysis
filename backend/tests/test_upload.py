import io
import logging

import pikepdf
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app


def _make_pdf_bytes(
    *,
    with_text: bool = True,
    pages: int = 1,
    password: str | None = None,
) -> bytes:
    """Create a minimal valid PDF in memory using pikepdf."""
    pdf = pikepdf.Pdf.new()
    for _ in range(pages):
        page = pdf.add_blank_page(page_size=(612, 792))
        if with_text:
            page["/Resources"] = pikepdf.Dictionary(
                Font=pikepdf.Dictionary(
                    F1=pikepdf.Dictionary(
                        Type=pikepdf.Name.Font,
                        Subtype=pikepdf.Name.Type1,
                        BaseFont=pikepdf.Name.Helvetica,
                    )
                )
            )
            stream = b"BT /F1 12 Tf 72 720 Td (SBI Statement Sample 100.00) Tj ET"
            page["/Contents"] = pikepdf.Stream(pdf, stream)

    buf = io.BytesIO()
    if password:
        pdf.save(
            buf,
            encryption=pikepdf.Encryption(owner=password, user=password, R=6),
        )
    else:
        pdf.save(buf)
    return buf.getvalue()


def _client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def test_upload_valid_text_pdf() -> None:
    pdf_bytes = _make_pdf_bytes(with_text=True, pages=2)
    res = _client().post(
        "/api/upload",
        files={"file": ("statement.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 200
    assert res.json() == {
        "status": "unlocked",
        "page_count": 2,
        "was_encrypted": False,
        "bank": "SBI",
        "transaction_count": 0,
        "reconciliation": None,
    }


def test_upload_encrypted_pdf_requires_password() -> None:
    pdf_bytes = _make_pdf_bytes(with_text=True, password="secret-dob")
    res = _client().post(
        "/api/upload",
        files={"file": ("protected.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "PASSWORD_REQUIRED"


def test_upload_encrypted_pdf_wrong_password() -> None:
    pdf_bytes = _make_pdf_bytes(with_text=True, password="secret-dob")
    res = _client().post(
        "/api/upload",
        files={"file": ("protected.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi", "password": "wrong-password"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "INVALID_PASSWORD"


def test_upload_encrypted_pdf_correct_password() -> None:
    pdf_bytes = _make_pdf_bytes(with_text=True, password="secret-dob")
    res = _client().post(
        "/api/upload",
        files={"file": ("protected.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi", "password": "secret-dob"},
    )
    assert res.status_code == 200
    assert res.json() == {
        "status": "unlocked",
        "page_count": 1,
        "was_encrypted": True,
        "bank": "SBI",
        "transaction_count": 0,
        "reconciliation": None,
    }


def test_upload_rejects_bad_magic_bytes() -> None:
    res = _client().post(
        "/api/upload",
        files={"file": ("fake.pdf", b"NOT_A_PDF_FILE", "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_PDF_HEADER"


def test_upload_rejects_bad_mime_type() -> None:
    pdf_bytes = _make_pdf_bytes()
    res = _client().post(
        "/api/upload",
        files={"file": ("statement.txt", pdf_bytes, "text/plain")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "INVALID_MIME_TYPE"


def test_upload_rejects_corrupted_pdf() -> None:
    res = _client().post(
        "/api/upload",
        files={"file": ("broken.pdf", b"%PDF-1.7\ngarbage-corrupted-body", "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "CORRUPTED_PDF"


def test_upload_rejects_scanned_pdf() -> None:
    pdf_bytes = _make_pdf_bytes(with_text=False, pages=1)
    res = _client().post(
        "/api/upload",
        files={"file": ("scanned.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "SCANNED_PDF_UNSUPPORTED"


def test_upload_rejects_oversized_file(monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    pdf_bytes = _make_pdf_bytes()
    res = _client().post(
        "/api/upload",
        files={"file": ("big.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 413
    assert res.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_upload_rejects_too_many_pages(monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_pdf_pages", 2)
    pdf_bytes = _make_pdf_bytes(pages=3)
    res = _client().post(
        "/api/upload",
        files={"file": ("many_pages.pdf", pdf_bytes, "application/pdf")},
        data={"bank": "sbi"},
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "TOO_MANY_PAGES"


def test_upload_logs_contain_no_filename_or_password(caplog) -> None:
    pdf_bytes = _make_pdf_bytes(with_text=True, password="my-secret-password-999")
    with caplog.at_level(logging.INFO):
        res = _client().post(
            "/api/upload",
            files={"file": ("ayush_sbi_jan_2026.pdf", pdf_bytes, "application/pdf")},
            data={"bank": "sbi", "password": "my-secret-password-999"},
        )
    assert res.status_code == 200
    assert "ayush_sbi_jan_2026.pdf" not in caplog.text
    assert "my-secret-password-999" not in caplog.text
