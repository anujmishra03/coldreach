"""CSV / Excel contact parsing, validation, and duplicate detection."""

from __future__ import annotations

import csv
import io
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from backend.app.config import get_settings
from backend.app.schemas import clean_text, normalize_email, valid_email

MAX_IMPORT_ROWS = 5_000

HEADER_ALIASES = {
    "company": ["company", "company_name", "organisation", "organization", "org"],
    "recipient_name": ["recipient_name", "name", "contact_name", "founder", "founders", "founder_names", "person"],
    "email": ["email", "to_email", "email_address", "contact_email", "recipient_email", "e-mail"],
    "job_role": ["job_role", "role", "title", "designation", "position"],
    "company_description": ["company_description", "description", "about", "about_company", "sector", "sub_sector", "industry"],
    "additional_context": ["additional_context", "context", "notes", "note", "extra", "comments"],
}


class ImportError(ValueError):
    """User-facing file import error."""


def normalize_header(header: str) -> str:
    return "".join(ch for ch in (header or "").strip().lower() if ch.isalnum() or ch in "_ ").replace(" ", "_").strip("_")


def parse_contact_file(filename: str, data: bytes) -> list[dict[str, str]]:
    settings = get_settings()
    max_bytes = settings.max_contacts_size_mb * 1024 * 1024
    if not data:
        raise ImportError("The uploaded file is empty.")
    if len(data) > max_bytes:
        raise ImportError(f"File is too large (max {settings.max_contacts_size_mb} MB).")
    lower = (filename or "").lower()
    if lower.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ImportError("CSV file must be UTF-8 encoded.") from exc
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ImportError("CSV file has no header row.")
        raw_rows = [dict(r) for r in reader]
    elif lower.endswith((".xlsx", ".xlsm")):
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise ImportError("Could not read Excel file. Upload a valid .xlsx file.") from exc
        try:
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            headers = next(rows_iter, None)
            if not headers:
                raise ImportError("Excel file has no header row.")
            header_names = [
                str(h).strip() if h is not None else get_column_letter(i + 1)
                for i, h in enumerate(headers)
            ]
            raw_rows = []
            for values in rows_iter:
                if all(v is None or str(v).strip() == "" for v in values):
                    continue
                raw_rows.append({
                    header_names[i] if i < len(header_names) else get_column_letter(i + 1):
                    ("" if v is None else str(v))
                    for i, v in enumerate(values)
                })
        finally:
            wb.close()
    else:
        raise ImportError("Upload a .csv or .xlsx file.")

    if len(raw_rows) > MAX_IMPORT_ROWS:
        raise ImportError(f"Too many rows (max {MAX_IMPORT_ROWS}).")

    mapped_rows = []
    for raw in raw_rows:
        normalized = {normalize_header(k): ("" if v is None else str(v)) for k, v in raw.items() if k}
        item: dict[str, str] = {}
        for field, aliases in HEADER_ALIASES.items():
            value = ""
            for alias in aliases:
                if alias in normalized and normalized[alias].strip():
                    value = normalized[alias]
                    break
            item[field] = clean_text(value, 4000)
        # Skip completely empty rows.
        if any(item.values()):
            mapped_rows.append(item)
    return mapped_rows


def evaluate_rows(
    rows: list[dict[str, str]], existing_emails: set[str]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return annotated preview rows and summary counts."""
    seen: set[str] = set()
    preview: list[dict[str, Any]] = []
    valid_count = invalid_count = duplicate_count = 0

    for idx, row in enumerate(rows, start=2):  # 2 = first data row when header is row 1
        email = normalize_email(row.get("email", ""))
        errors: list[str] = []
        warnings: list[str] = []
        is_duplicate = False

        if not email:
            errors.append("Missing email address")
        elif not valid_email(email):
            errors.append("Invalid email address format")

        if not row.get("company"):
            warnings.append("Company name is missing")
        if not row.get("recipient_name"):
            warnings.append("Recipient name is missing — a conservative greeting will be used")
        if not row.get("company_description") and not row.get("additional_context"):
            warnings.append("No company context — generic personalization only")

        if email:
            if email in seen:
                errors.append("Duplicate email in this file")
                is_duplicate = True
            elif email in existing_emails:
                errors.append("Contact already exists in your address book")
                is_duplicate = True
            seen.add(email)

        valid = not errors
        if valid:
            valid_count += 1
        else:
            invalid_count += 1
        if is_duplicate:
            duplicate_count += 1

        preview.append({
            "row_number": idx,
            "company": row.get("company", ""),
            "recipient_name": row.get("recipient_name", ""),
            "email": email,
            "job_role": row.get("job_role", ""),
            "company_description": row.get("company_description", ""),
            "additional_context": row.get("additional_context", ""),
            "valid": valid,
            "errors": errors,
            "warnings": warnings,
            "is_duplicate": is_duplicate,
        })

    return preview, {
        "total_rows": len(preview),
        "valid_rows": valid_count,
        "invalid_rows": invalid_count,
        "duplicate_rows": duplicate_count,
    }
