"""PDF validation and text extraction with clear, actionable error messages."""

from __future__ import annotations

import io

from pypdf import PdfReader
from pypdf.errors import PdfReadError, PdfStreamError

from backend.app.config import get_settings


class PDFExtractionError(ValueError):
    """User-facing PDF validation/extraction failure."""


def validate_pdf_upload(filename: str, data: bytes) -> None:
    settings = get_settings()
    lower = (filename or "").lower()
    if not lower.endswith(".pdf"):
        raise PDFExtractionError("Only PDF files (.pdf) are accepted for resumes.")
    if not data:
        raise PDFExtractionError("The uploaded file is empty.")
    max_bytes = settings.max_resume_size_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise PDFExtractionError(
            f"Resume is too large (max {settings.max_resume_size_mb} MB)."
        )
    if not data.lstrip()[:5].startswith(b"%PDF-"):
        raise PDFExtractionError("The file does not appear to be a valid PDF.")


def extract_pdf_text(data: bytes, filename: str = "resume.pdf") -> str:
    """Extract readable text; raises PDFExtractionError with actionable guidance."""
    validate_pdf_upload(filename, data)
    settings = get_settings()
    try:
        reader = PdfReader(io.BytesIO(data))
    except (PdfReadError, PdfStreamError, OSError, ValueError, KeyError, IndexError) as exc:
        raise PDFExtractionError(
            "Could not read this PDF file. It may be corrupted or unsupported. "
            "Try exporting your resume as a standard text-based PDF."
        ) from exc

    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise PDFExtractionError(
                    "This PDF is password-protected. Please upload an unprotected PDF."
                )
        except PDFExtractionError:
            raise
        except Exception as exc:
            raise PDFExtractionError("This PDF is password-protected and could not be opened.") from exc

    if len(reader.pages) > settings.max_resume_pages:
        raise PDFExtractionError(
            f"PDF has too many pages (max {settings.max_resume_pages})."
        )

    chunks = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            chunks.append(text.strip())
    full_text = "\n\n".join(chunks).strip()
    if len(full_text) < 20:
        raise PDFExtractionError(
            "No readable text could be extracted from this PDF (it may be a scanned image). "
            "Please upload a text-based PDF or enter your profile information manually."
        )
    return full_text[:100_000]
