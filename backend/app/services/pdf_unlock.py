import io
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
import pikepdf

from app.core.errors import AppError

logger = logging.getLogger("app.pdf")

ALLOWED_MIME_TYPES = frozenset({"application/pdf", "application/x-pdf"})
PDF_MAGIC_PREFIX = b"%PDF-"


@dataclass(frozen=True)
class UnlockedPDF:
    """Result of validating and unlocking an uploaded PDF in isolation."""

    unlocked_bytes: bytes
    page_count: int
    was_encrypted: bool


def validate_and_unlock_pdf(
    raw_bytes: bytes,
    content_type: str | None,
    password: str | None,
    max_bytes: int,
    max_pages: int,
) -> UnlockedPDF:
    """
    Validate file size, MIME type, PDF magic header, page limits, and text layer.
    Processes the PDF inside an isolated per-request temporary directory that is
    deleted immediately when this function returns or raises.
    """
    if len(raw_bytes) == 0:
        raise AppError(
            code="EMPTY_FILE",
            message="The uploaded file is empty.",
            status_code=400,
        )

    if len(raw_bytes) > max_bytes:
        limit_mb = round(max_bytes / (1024 * 1024), 1)
        raise AppError(
            code="FILE_TOO_LARGE",
            message=f"File exceeds the {limit_mb} MB upload limit.",
            status_code=413,
        )

    if content_type is not None:
        normalized_mime = content_type.split(";")[0].strip().lower()
        if normalized_mime and normalized_mime not in ALLOWED_MIME_TYPES:
            raise AppError(
                code="INVALID_MIME_TYPE",
                message="Only PDF files are supported.",
                status_code=400,
            )

    if not raw_bytes.startswith(PDF_MAGIC_PREFIX):
        raise AppError(
            code="INVALID_PDF_HEADER",
            message="The uploaded file is not a valid PDF.",
            status_code=400,
        )

    # Isolate any disk-backed PDF handling inside a short-lived temp directory.
    with tempfile.TemporaryDirectory(prefix="bsa_upload_") as tmp_dir:
        tmp_path = Path(tmp_dir) / "input.pdf"
        tmp_path.write_bytes(raw_bytes)

        try:
            with pikepdf.open(tmp_path, password=password or "") as pdf:
                was_encrypted = pdf.is_encrypted
                page_count = len(pdf.pages)

                if page_count == 0:
                    raise AppError(
                        code="EMPTY_PDF",
                        message="The uploaded PDF contains no pages.",
                        status_code=422,
                    )

                if page_count > max_pages:
                    raise AppError(
                        code="TOO_MANY_PAGES",
                        message=f"PDF exceeds the {max_pages}-page limit.",
                        status_code=422,
                    )

                unlocked_stream = io.BytesIO()
                pdf.save(unlocked_stream)
                unlocked_bytes = unlocked_stream.getvalue()
        except pikepdf.PasswordError as exc:
            if password:
                raise AppError(
                    code="INVALID_PASSWORD",
                    message="Incorrect PDF password.",
                    status_code=422,
                ) from exc
            raise AppError(
                code="PASSWORD_REQUIRED",
                message="This PDF is password-protected. Please enter the password.",
                status_code=422,
            ) from exc
        except AppError:
            raise
        except pikepdf.PdfError as exc:
            raise AppError(
                code="CORRUPTED_PDF",
                message="The uploaded PDF is corrupted or unreadable.",
                status_code=400,
            ) from exc

    # Verify the PDF has extractable text (reject scanned/image-only PDFs).
    _ensure_has_text_layer(unlocked_bytes)

    logger.info(
        "PDF validated and unlocked",
        extra={"status_code": 200},
    )

    return UnlockedPDF(
        unlocked_bytes=unlocked_bytes,
        page_count=page_count,
        was_encrypted=was_encrypted,
    )


def _ensure_has_text_layer(unlocked_bytes: bytes) -> None:
    """Check the first few pages for extractable text to reject scanned PDFs."""
    try:
        with pdfplumber.open(io.BytesIO(unlocked_bytes)) as pdf:
            has_text = False
            for page in pdf.pages[:3]:
                text = page.extract_text() or ""
                if text.strip():
                    has_text = True
                    break
            if not has_text:
                raise AppError(
                    code="SCANNED_PDF_UNSUPPORTED",
                    message=(
                        "This PDF appears to be scanned or image-only. "
                        "Only text-based PDFs are supported."
                    ),
                    status_code=422,
                )
    except AppError:
        raise
    except Exception as exc:
        raise AppError(
            code="CORRUPTED_PDF",
            message="Failed to inspect PDF text layer.",
            status_code=400,
        ) from exc
