"""Build personalized outreach emails from a user-supplied contacts CSV and draft template.

The original single-person hardcoded data has been archived in legacy/build_emails.py.
This version is generic and reusable:

  python build_emails.py --contacts contacts.csv --template draft.txt --output emails.csv

contacts.csv columns: company,founders,email,sector,sub
draft.txt supports placeholders: {greet}, {company}, {sector}, {sub}
"""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path

GENERIC_LOCAL_PARTS = {
    "info", "support", "careers", "hr", "hello", "contact", "admin", "business",
    "ask", "help", "feedback", "team", "sales", "marketing", "jobs", "noreply",
    "no-reply", "office", "enquiries", "inquiry", "reach",
}
FOUNDER_ALIAS_LOCAL_PARTS = {"founders", "founder", "cofounders", "co-founder"}


def classify_email(email: str, founders: str = "") -> str:
    local = (email or "").split("@")[0].strip().lower()
    if local in FOUNDER_ALIAS_LOCAL_PARTS:
        return "founders-alias"
    if local in GENERIC_LOCAL_PARTS:
        return "generic-role"
    names = [f.strip().split()[0].lower() for f in (founders or "").split(",") if f.strip()]
    for name in names:
        if len(name) >= 3 and local.startswith(name[:3]):
            return "personal"
    return "personal-name"


def greeting(founders: str, email: str) -> str:
    local = (email or "").split("@")[0].lower()
    names = [f.strip().split()[0] for f in (founders or "").split(",") if f.strip()]
    if local in FOUNDER_ALIAS_LOCAL_PARTS or local in GENERIC_LOCAL_PARTS:
        if names:
            return "Hi " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])
        return "Hi team"
    for name in names:
        if len(name) >= 3 and local.startswith(name.lower()[:3]):
            return f"Hi {name}"
    if names:
        return "Hi " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])
    return "Hi team"


def build_rows(contacts: list[dict], template: str, sender_name: str = "") -> list[dict]:
    rows = []
    for c in contacts:
        company = (c.get("company") or "").strip()
        email = (c.get("email") or c.get("to_email") or "").strip()
        founders = (c.get("founders") or c.get("founder_names") or "").strip()
        sector = (c.get("sector") or "").strip()
        sub = (c.get("sub") or c.get("sub_sector") or "").strip()
        greet = greeting(founders, email)
        body = template.format(
            greet=greet, company=company, sector=sector, sub=sub,
            recipient_name=(c.get("recipient_name") or greet.replace("Hi ", "")).strip(),
            sender_name=sender_name,
        )
        subject = (c.get("subject") or f"Reaching out regarding {company}").strip()
        rows.append({
            "company": company,
            "founder_names": founders,
            "to_email": email,
            "email_type": classify_email(email, founders),
            "email_source": c.get("email_source", "user-provided CSV"),
            "verification_status": c.get("verification_status", "unverified"),
            "sector": sector,
            "subject": subject,
            "body": body,
            "status": "pending",
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate outreach emails CSV from user input.")
    ap.add_argument("--contacts", required=True, help="Path to contacts CSV.")
    ap.add_argument("--template", required=True, help="Path to email draft template file.")
    ap.add_argument("--output", default="emails.csv", help="Output CSV path.")
    ap.add_argument("--sender-name", default="", help="Optional sender name for template placeholder.")
    ap.add_argument("--force", action="store_true", help="Overwrite existing output file.")
    args = ap.parse_args(argv)

    if os.path.exists(args.output) and not args.force:
        print(f"Refusing to overwrite existing {args.output}. Use --force to regenerate.")
        return 1

    with open(args.contacts, newline="", encoding="utf-8") as f:
        contacts = list(csv.DictReader(f))
    template = Path(args.template).read_text(encoding="utf-8")
    rows = build_rows(contacts, template, args.sender_name)

    fieldnames = [
        "company", "founder_names", "to_email", "email_type", "email_source",
        "verification_status", "sector", "subject", "body", "status",
    ]
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    print(f"{len(rows)} emails written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
