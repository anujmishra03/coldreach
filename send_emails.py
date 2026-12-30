"""
Send outreach emails from a CSV via SMTP (generic, reusable CLI).

All personal values (sender, resume, SMTP credentials) come from CLI arguments
or environment variables — nothing about any specific person is hardcoded.

Safety defaults:
- Dry-run by default (no emails sent).
- Requires --send to actually send.
- Limits how many emails are sent per run (default 10, hard cap 25).
- Tracks sent/failed/pending state in a JSON state file to prevent duplicates.
- Stops immediately on authentication failures.

Password handling (important):
- Reads GMAIL_APP_PASSWORD from the environment.
- Strips spaces around and between password groups (does not truncate).
- Accepts non-empty passwords of MIN_PASSWORD_LENGTH characters or longer (default 15).
- Does NOT require exactly 16 characters.
- Never prints or logs the password.

NOTE: Passing local validation does NOT guarantee Gmail will accept the password.
If Gmail rejects the credentials (535 BadCredentials), the password/app-password
may be invalid, revoked, or the account may be in a recovery/security hold.

Usage:
  python send_emails.py                         # dry run (default)
  python send_emails.py --send --limit 5        # send up to 5 pending emails
  python send_emails.py --send --test-email you@example.com
  python send_emails.py --status

Setup:
  1. Enable 2-Step Verification on the Google account.
  2. Create an App Password: https://myaccount.google.com/apppasswords
  3. Set environment variables (see .env.example). Never hardcode secrets.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import smtplib
import socket
import ssl
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CSV = BASE_DIR / "emails.csv"
DEFAULT_STATE = BASE_DIR / "send_state.json"
DEFAULT_RESUME = BASE_DIR / "resume.pdf"
DEFAULT_SENDER = ""
DEFAULT_DOTENV = BASE_DIR / ".env"
DEFAULT_LOG = BASE_DIR / "send_log.csv"
DEFAULT_REPORT = BASE_DIR / "outreach_report.md"

DEFAULT_MIN_PASSWORD_LENGTH = 15
DEFAULT_SMTP_HOST = "smtp.gmail.com"
DEFAULT_SMTP_PORT = 587
DEFAULT_SMTP_MODE = "starttls"  # "starttls" or "ssl"
DEFAULT_TIMEOUT = 30
DEFAULT_DELAY_MIN = 45
DEFAULT_DELAY_MAX = 90
DEFAULT_LIMIT = 10
HARD_MAX_PER_RUN = 25
MAX_AUTH_ATTEMPTS_PER_RUN = 1  # never hammer auth during recovery hold

GENERIC_LOCAL_PARTS = {
    "info", "support", "careers", "hr", "hello", "contact", "admin", "business",
    "ask", "help", "feedback", "team", "sales", "marketing", "jobs", "noreply",
    "no-reply", "office", "enquiries", "inquiry", "reach",
}
FOUNDER_ALIAS_LOCAL_PARTS = {"founders", "founder", "cofounders", "co-founder"}


class ConfigError(ValueError):
    """Invalid/missing local configuration."""


class AuthError(RuntimeError):
    """SMTP authentication failed."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_dotenv_file(path: Path = DEFAULT_DOTENV, *, override: bool = False) -> Dict[str, str]:
    """Load a simple .env file into os.environ.

    - Does not override existing environment variables by default.
    - Supports lines like KEY=VALUE, optional 'export ' prefix, and # comments.
    - Strips surrounding single/double quotes from values.
    - Ignores blank/invalid lines.
    - Never logs secret values.
    Returns a dict of keys that were loaded (values redacted to '').
    """
    loaded: Dict[str, str] = {}
    if not path.exists():
        return loaded
    try:
        content = path.read_text(encoding="utf-8")
    except Exception as e:
        # Do not fail the whole script just because .env can't be read; caller may have env vars set.
        print(f"WARNING: Could not read .env file at {path}: {e}", file=sys.stderr)
        return loaded

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        # Remove matching surrounding quotes.
        if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
            value = value[1:-1]
        # Do not override existing env vars unless explicitly requested.
        if not override and os.environ.get(key) is not None:
            continue
        os.environ[key] = value
        loaded[key] = ""
    return loaded


def classify_email(email: str, founder_names: str = "") -> str:
    """Classify an email address type without guessing ownership."""
    local = normalize_email(email).split("@")[0] if "@" in (email or "") else ""
    if local in FOUNDER_ALIAS_LOCAL_PARTS:
        return "founders-alias"
    if local in GENERIC_LOCAL_PARTS:
        return "generic-role"
    # Heuristic: if local part matches a founder first name, treat as personal.
    for part in [p.strip() for p in (founder_names or "").replace(",", " ").split() if p.strip()]:
        if len(part) >= 3 and local.startswith(part.lower()[:3]):
            return "personal"
    # If it contains a dot or looks name-like and not a known generic, call it personal-ish.
    if "." in local or "-" in local or "_" in local:
        return "personal-name"
    return "personal-name"


def is_generic_email(email: str) -> bool:
    local = normalize_email(email).split("@")[0] if "@" in (email or "") else ""
    return local in GENERIC_LOCAL_PARTS


def load_password(env_name: str = "GMAIL_APP_PASSWORD", min_length: Optional[int] = None) -> str:
    """Load and validate the SMTP password from an environment variable.

    - Strips surrounding whitespace and removes internal whitespace (spaces/tabs/newlines).
    - Requires a non-empty value.
    - Requires length >= min_length (default: MIN_PASSWORD_LENGTH env or 15).
    - Does NOT enforce an upper/exact length and does NOT modify non-whitespace characters.
    - Never logs or returns a masked value for printing except length metadata.
    """
    raw = os.environ.get(env_name)
    if raw is None:
        raise ConfigError(
            f"{env_name} is missing. Set it as an environment variable (see .env.example)."
        )

    # Remove accidental whitespace around and inside the value (spaces, tabs, newlines).
    # This preserves the actual password characters and does not truncate or pad.
    password = "".join(raw.split())

    if not password:
        raise ConfigError(f"{env_name} is empty after trimming.")

    if min_length is None:
        env_min = os.environ.get("MIN_PASSWORD_LENGTH", "").strip()
        if env_min:
            try:
                min_length = int(env_min)
            except ValueError as e:
                raise ConfigError("MIN_PASSWORD_LENGTH must be an integer.") from e
        else:
            min_length = DEFAULT_MIN_PASSWORD_LENGTH

    if min_length < 1:
        raise ConfigError("MIN_PASSWORD_LENGTH must be >= 1.")

    if len(password) < min_length:
        raise ConfigError(
            f"{env_name} is too short ({len(password)} characters after whitespace normalization). "
            f"Minimum allowed is {min_length}. "
            "The configured value is preserved as-is except whitespace removal; "
            "it is not truncated or padded. "
            "Note: a 15-character value can pass local validation, but Gmail may still "
            "reject it if it is not a valid active Google App Password for this account."
        )

    return password


def password_metadata(password: str) -> str:
    """Safe metadata for display (never includes the password)."""
    return f"loaded ({len(password)} characters)"


def load_state(path: Path) -> Dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ConfigError(f"Could not read state file {path}: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"State file {path} must contain a JSON object.")
    return data


def save_state(path: Path, state: Dict[str, dict]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def load_rows(csv_path: Path) -> List[dict]:
    if not csv_path.exists():
        raise ConfigError(f"CSV file not found: {csv_path}")
    with csv_path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ConfigError(f"CSV file is empty: {csv_path}")
    required = {"company", "to_email", "subject", "body"}
    missing = required - set(rows[0].keys())
    if missing:
        raise ConfigError(f"CSV is missing required columns: {sorted(missing)}")
    return rows


def write_rows(csv_path: Path, rows: List[dict]) -> None:
    if not rows:
        return
    fieldnames = list(rows[0].keys())
    # Ensure status column exists for visibility.
    if "status" not in fieldnames:
        fieldnames.append("status")
        for r in rows:
            r.setdefault("status", "pending")
    tmp = csv_path.with_suffix(csv_path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(csv_path)


def is_valid_email(email: str) -> bool:
    email = (email or "").strip()
    # Conservative basic check; avoids false positives without being over-strict.
    return "@" in email and "." in email.split("@")[-1] and " " not in email


def get_smtp_settings(args: argparse.Namespace) -> Tuple[str, int, str, int]:
    host = args.smtp_host or os.environ.get("SMTP_HOST", DEFAULT_SMTP_HOST)
    port_raw = args.smtp_port or os.environ.get("SMTP_PORT")
    mode = (args.smtp_mode or os.environ.get("SMTP_MODE", DEFAULT_SMTP_MODE)).lower()
    timeout_raw = args.timeout or os.environ.get("SMTP_TIMEOUT")

    if mode not in {"starttls", "ssl"}:
        raise ConfigError("SMTP_MODE must be 'starttls' or 'ssl'.")

    if port_raw is None or str(port_raw).strip() == "":
        port = 465 if mode == "ssl" else DEFAULT_SMTP_PORT
    else:
        try:
            port = int(port_raw)
        except ValueError as e:
            raise ConfigError("SMTP_PORT must be an integer.") from e

    if timeout_raw is None or str(timeout_raw).strip() == "":
        timeout = DEFAULT_TIMEOUT
    else:
        try:
            timeout = int(timeout_raw)
        except ValueError as e:
            raise ConfigError("SMTP_TIMEOUT must be an integer.") from e

    if port < 1 or port > 65535:
        raise ConfigError("SMTP_PORT must be between 1 and 65535.")
    if timeout < 1:
        raise ConfigError("SMTP_TIMEOUT must be >= 1.")

    return host, port, mode, timeout


def smtp_connect_and_login(
    *,
    host: str,
    port: int,
    mode: str,
    timeout: int,
    username: str,
    password: str,
) -> smtplib.SMTP:
    """Connect to SMTP server, perform STARTTLS/EHLO as needed, and authenticate.

    Raises AuthError for authentication failures. Raises RuntimeError for network/SMTP errors.
    Never includes the password in error messages.
    """
    context = ssl.create_default_context()
    server: Optional[smtplib.SMTP] = None
    try:
        if mode == "ssl":
            server = smtplib.SMTP_SSL(host=host, port=port, timeout=timeout, context=context)
            server.ehlo()
        else:
            server = smtplib.SMTP(host=host, port=port, timeout=timeout)
            server.ehlo()
            # STARTTLS flow (explicitly EHLO before and after STARTTLS).
            server.starttls(context=context)
            server.ehlo()

        # Authenticate. The full password value is passed through unchanged.
        try:
            server.login(username, password)
        except smtplib.SMTPAuthenticationError as e:
            # Do not include credentials. Include SMTP code/response for diagnosis.
            code = getattr(e, "smtp_code", None)
            resp = getattr(e, "smtp_error", b"")
            if isinstance(resp, bytes):
                resp_text = resp.decode("utf-8", errors="replace")
            else:
                resp_text = str(resp)
            raise AuthError(
                "SMTP authentication failed (Gmail rejected the credentials). "
                f"Server response: {code} {resp_text}. "
                "This usually means the App Password is invalid/revoked, the account is not "
                "eligible for App Password auth, or Google is blocking sign-in (e.g. recovery/security hold). "
                "Local password validation does not guarantee Gmail acceptance."
            ) from e
        except smtplib.SMTPException as e:
            raise RuntimeError(f"SMTP error during login: {e.__class__.__name__}: {e}") from e

        return server
    except Exception:
        if server is not None:
            try:
                server.quit()
            except Exception:
                try:
                    server.close()
                except Exception:
                    pass
        raise


def build_message(*, sender: str, to_email: str, subject: str, body: str, resume_path: Path) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    if not resume_path.exists():
        raise ConfigError(f"Resume file not found: {resume_path}")
    data = resume_path.read_bytes()
    msg.add_attachment(
        data,
        maintype="application",
        subtype="pdf",
        filename=resume_path.name,
    )
    return msg


def should_skip(row: dict, state: Dict[str, dict]) -> Optional[str]:
    email = normalize_email(row.get("to_email", ""))
    if not email:
        return "missing recipient email"
    if not is_valid_email(email):
        return "invalid recipient email format"
    entry = state.get(email, {})
    status = (entry.get("status") or "").lower()
    if status == "sent":
        return "already sent (tracked)"
    if status == "sending":
        return "marked as in-progress (check manually before retrying)"
    # Also respect CSV status if present (legacy/manual).
    csv_status = (row.get("status") or "").strip().lower()
    if csv_status == "sent":
        return "already marked sent in CSV"
    return None


def mark_state(state: Dict[str, dict], email: str, **fields) -> None:
    key = normalize_email(email)
    entry = state.setdefault(key, {})
    entry.update(fields)
    entry["updated_at"] = utc_now()


def send_with_retries(
    *,
    server: smtplib.SMTP,
    msg: EmailMessage,
    max_retries: int,
) -> None:
    """Send a message with limited retry for temporary errors.

    Authentication errors are not retried here (login happens once up front).
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            server.send_message(msg)
            return
        except smtplib.SMTPRecipientsRefused as e:
            # Recipient-specific; not a transient server auth issue.
            raise RuntimeError(f"Recipient refused: {e}") from e
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, OSError) as e:
            if attempt > max_retries:
                raise RuntimeError(f"Temporary SMTP/network error after {attempt} attempts: {e}") from e
            sleep_s = min(5 * attempt, 15)
            print(f"  temporary error ({e.__class__.__name__}); retrying in {sleep_s}s...")
            time.sleep(sleep_s)
        except smtplib.SMTPResponseException as e:
            # 4xx = transient, 5xx = permanent (except auth which was handled at login).
            if 400 <= getattr(e, "smtp_code", 0) < 500 and attempt <= max_retries:
                sleep_s = min(5 * attempt, 15)
                print(f"  temporary SMTP {e.smtp_code} error; retrying in {sleep_s}s...")
                time.sleep(sleep_s)
                continue
            raise RuntimeError(f"SMTP error {getattr(e, 'smtp_code', '?')}: {e}") from e
        except smtplib.SMTPException as e:
            raise RuntimeError(f"SMTP error: {e.__class__.__name__}: {e}") from e


def format_summary(state: Dict[str, dict], rows: List[dict]) -> str:
    counts = {"sent": 0, "failed": 0, "pending": 0, "other": 0}
    for r in rows:
        email = normalize_email(r.get("to_email", ""))
        st = (state.get(email, {}).get("status") or r.get("status") or "pending").lower()
        if st in counts:
            counts[st] += 1
        else:
            counts["other"] += 1
    total = len(rows)
    return (
        f"Total: {total} | sent: {counts['sent']} | failed: {counts['failed']} | "
        f"pending: {counts['pending']} | other: {counts['other']}"
    )


def row_email_type(row: dict) -> str:
    explicit = (row.get("email_type") or "").strip().lower()
    if explicit:
        return explicit
    return classify_email(row.get("to_email", ""), row.get("founder_names", "") or row.get("founders", ""))


def row_is_generic(row: dict) -> bool:
    t = row_email_type(row)
    return t in {"generic-role", "generic"}


def row_priority(row: dict) -> int:
    # Lower is higher priority. Personal founder emails first, then founders alias, then unknown, then generic.
    t = row_email_type(row)
    if t == "personal":
        return 0
    if t == "founders-alias":
        return 1
    if t == "personal-name":
        return 2
    if t in {"generic-role", "generic"}:
        return 4
    return 3


def append_send_log(log_path: Path, record: dict) -> None:
    log_path = Path(log_path)
    fieldnames = [
        "timestamp", "company", "to_email", "founder_names", "email_type",
        "verification_status", "status", "error", "subject",
    ]
    exists = log_path.exists()
    # Ensure parent exists (BASE_DIR normally exists).
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        if not exists:
            w.writeheader()
        row = {k: record.get(k, "") for k in fieldnames}
        w.writerow(row)


def build_report(rows: List[dict], state: Dict[str, dict]) -> str:
    lines: List[str] = []
    lines.append("# Outreach Report")
    lines.append("")
    lines.append(f"Generated: {utc_now()}")
    lines.append("")

    total = len(rows)
    sent = failed = pending = 0
    generic = 0
    personal = 0
    founders_alias = 0
    verified = 0
    for r in rows:
        email = normalize_email(r.get("to_email", ""))
        st = (state.get(email, {}).get("status") or r.get("status") or "pending").lower()
        if st == "sent":
            sent += 1
        elif st == "failed":
            failed += 1
        else:
            pending += 1
        et = row_email_type(r)
        if et in {"generic-role", "generic"}:
            generic += 1
        elif et == "founders-alias":
            founders_alias += 1
        else:
            personal += 1
        vs = (r.get("verification_status") or "").strip().lower()
        if vs and vs not in {"unverified", "unverified_public_listing", "unknown"}:
            verified += 1

    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Total rows: {total}")
    lines.append(f"- Sent: {sent}")
    lines.append(f"- Failed: {failed}")
    lines.append(f"- Pending/other: {pending}")
    lines.append(f"- Personal/person-name emails: {personal}")
    lines.append(f"- Founders alias emails (founders@): {founders_alias}")
    lines.append(f"- Generic/role-based emails: {generic}")
    lines.append(f"- Marked verified (non-unverified): {verified}")
    lines.append("")
    lines.append("## Safety / Verification Notes")
    lines.append("")
    lines.append("- No email addresses were guessed or pattern-generated.")
    lines.append("- Generic role-based addresses (info@, support@, careers@, etc.) are flagged and should not be prioritized over verified founder contacts.")
    lines.append("- Gmail SMTP acceptance depends on Google account/app-password validity; local password checks do not guarantee acceptance.")
    lines.append("")
    lines.append("## Rows")
    lines.append("")
    lines.append("| Company | Founder(s) | Email | Type | Source | Verification | Status | Last Error |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for r in rows:
        email = normalize_email(r.get("to_email", ""))
        entry = state.get(email, {})
        st = entry.get("status") or r.get("status") or "pending"
        err = (entry.get("last_error") or "").replace("\n", " ").replace("|", "/")
        founder = (r.get("founder_names") or r.get("founders") or "").replace("|", "/")
        et = row_email_type(r)
        src = (r.get("email_source") or "").replace("|", "/")
        vs = (r.get("verification_status") or "").replace("|", "/")
        lines.append(f"| {r.get('company','')} | {founder} | {r.get('to_email','')} | {et} | {src} | {vs} | {st} | {err} |")
    lines.append("")
    return "\n".join(lines)


def cmd_report(args: argparse.Namespace) -> int:
    rows = load_rows(Path(args.csv))
    state = load_state(Path(args.state))
    report = build_report(rows, state)
    out = Path(args.report_out)
    out.write_text(report, encoding="utf-8")
    print(f"Report written to: {out}")
    # Also print summary.
    print(format_summary(state, rows))
    return 0


def diagnose_smtp(*, host: str, username: str, password: Optional[str], timeout: int) -> int:
    """Run SMTP diagnostics for both SSL(465) and STARTTLS(587).

    Never prints the password. Reports each step clearly.
    Returns 0 if at least one mode authenticated (or connect-only when no password), else 1.
    """
    modes = [
        ("starttls", 587),
        ("ssl", 465),
    ]
    print("=== SMTP Diagnostic ===")
    print(f"Host: {host}")
    print(f"Username: {username}")
    print(f"Password: {'(not set; connect/TLS only)' if not password else password_metadata(password)}")
    print(f"Timeout: {timeout}s")
    print("")

    # DNS
    print("[DNS] Resolving host...")
    try:
        infos = socket.getaddrinfo(host, None)
        ips = sorted({i[4][0] for i in infos})
        print(f"[DNS] OK - {host} resolved to {', '.join(ips[:5])}")
    except Exception as e:
        print(f"[DNS] FAIL - {e.__class__.__name__}: {e}")
        print("Diagnosis: DNS resolution failed. Check network/DNS/VPN/proxy settings.")
        return 1

    any_auth_ok = False
    any_connect_ok = False
    for mode, port in modes:
        print("")
        print(f"[{mode.upper()}:{port}] Testing {mode} on {host}:{port} ...")
        server = None
        try:
            context = ssl.create_default_context()
            if mode == "ssl":
                server = smtplib.SMTP_SSL(host=host, port=port, timeout=timeout, context=context)
                server.ehlo()
                print(f"[{mode.upper()}:{port}] TCP+TLS connect: OK")
            else:
                server = smtplib.SMTP(host=host, port=port, timeout=timeout)
                server.ehlo()
                print(f"[{mode.upper()}:{port}] TCP connect: OK")
                server.starttls(context=context)
                server.ehlo()
                print(f"[{mode.upper()}:{port}] STARTTLS: OK")
            any_connect_ok = True

            if not password:
                print(f"[{mode.upper()}:{port}] AUTH: skipped (no password provided)")
                try:
                    server.noop()
                    print(f"[{mode.upper()}:{port}] NOOP: OK")
                except Exception as e:
                    print(f"[{mode.upper()}:{port}] NOOP: {e.__class__.__name__}: {e}")
            else:
                try:
                    server.login(username, password)
                    print(f"[{mode.upper()}:{port}] AUTH: OK (Gmail accepted the credentials)")
                    any_auth_ok = True
                except smtplib.SMTPAuthenticationError as e:
                    code = getattr(e, "smtp_code", None)
                    resp = getattr(e, "smtp_error", b"")
                    if isinstance(resp, bytes):
                        resp_text = resp.decode("utf-8", errors="replace")
                    else:
                        resp_text = str(resp)
                    print(f"[{mode.upper()}:{port}] AUTH: FAIL - {code} {resp_text}")
                    print(
                        f"[{mode.upper()}:{port}] Diagnosis: Gmail rejected the credentials. "
                        "Common causes: wrong/revoked App Password, App Password not created for this account, "
                        "2-Step Verification/App Password not available, account recovery/security hold, "
                        "or wrong sender account. The password was passed through unchanged (no truncation/padding)."
                    )
                except smtplib.SMTPException as e:
                    print(f"[{mode.upper()}:{port}] AUTH: ERROR - {e.__class__.__name__}: {e}")
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, socket.timeout, TimeoutError, OSError) as e:
            print(f"[{mode.upper()}:{port}] CONNECT/TLS: FAIL - {e.__class__.__name__}: {e}")
        except ssl.SSLError as e:
            print(f"[{mode.upper()}:{port}] TLS: FAIL - {e.__class__.__name__}: {e}")
        except Exception as e:
            print(f"[{mode.upper()}:{port}] ERROR - {e.__class__.__name__}: {e}")
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    try:
                        server.close()
                    except Exception:
                        pass

    print("")
    print("=== Diagnostic Result ===")
    if password:
        if any_auth_ok:
            print("RESULT: Authentication succeeded on at least one mode. Safe to send a test email first.")
            return 0
        print("RESULT: Authentication did NOT succeed. Do not attempt bulk send.")
        if any_connect_ok:
            print("Reason: Network/TLS worked, but Gmail rejected the credential(s) or auth failed.")
        else:
            print("Reason: Connection/TLS failed; fix network/connectivity before testing credentials.")
        return 1
    else:
        if any_connect_ok:
            print("RESULT: Connectivity/TLS succeeded (no password provided, so auth was not tested).")
            return 0
        print("RESULT: Connectivity/TLS failed.")
        return 1


def cmd_status(args: argparse.Namespace) -> int:
    rows = load_rows(Path(args.csv))
    state = load_state(Path(args.state))
    print(format_summary(state, rows))
    # Show per-row detail.
    for r in rows:
        email = normalize_email(r.get("to_email", ""))
        entry = state.get(email, {})
        st = entry.get("status") or r.get("status") or "pending"
        err = entry.get("last_error")
        extra = f" | last_error={err}" if err else ""
        print(f"- {r.get('company','?')} <{r.get('to_email','?')}>: {st}{extra}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Send outreach emails from CSV via Gmail SMTP.")
    p.add_argument("--send", action="store_true", help="Actually send emails. Default is dry-run.")
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                   help=f"Max emails to process this run (default {DEFAULT_LIMIT}, hard cap {HARD_MAX_PER_RUN}).")
    p.add_argument("--test-email", metavar="ADDRESS",
                   help="Send a single test email to ADDRESS (does not use CSV rows).")
    p.add_argument("--test-self", action="store_true",
                   help="Send a single test email to the sender address (GMAIL_ADDRESS).")
    p.add_argument("--csv", default=str(DEFAULT_CSV), help="Path to emails CSV.")
    p.add_argument("--state", default=str(DEFAULT_STATE), help="Path to JSON state file.")
    p.add_argument("--log", default=str(DEFAULT_LOG), help="Path to send log CSV.")
    p.add_argument("--resume", default=str(DEFAULT_RESUME), help="Path to resume PDF attachment.")
    p.add_argument("--sender", default=None,
                   help="Sender email address (or set GMAIL_ADDRESS env / .env).")
    p.add_argument("--smtp-host", default=None, help="SMTP host (default: smtp.gmail.com).")
    p.add_argument("--smtp-port", default=None, help="SMTP port (default: 587 for starttls, 465 for ssl).")
    p.add_argument("--smtp-mode", choices=["starttls", "ssl"], default=None,
                   help="SMTP mode: starttls (default) or ssl.")
    p.add_argument("--timeout", type=int, default=None, help="SMTP timeout seconds (default 30).")
    p.add_argument("--delay-min", type=int, default=None,
                   help="Minimum delay between sends in seconds (default 45, or SEND_DELAY_MIN_SECONDS).")
    p.add_argument("--delay-max", type=int, default=None,
                   help="Maximum delay between sends in seconds (default 90, or SEND_DELAY_MAX_SECONDS).")
    p.add_argument("--max-retries", type=int, default=2, help="Max retries for temporary send errors (default 2).")
    p.add_argument("--status", action="store_true", help="Show status summary and exit.")
    p.add_argument("--dry-run", action="store_true", help="Force dry-run (default behavior).")
    p.add_argument("--diagnose", action="store_true",
                   help="Run SMTP diagnostics (DNS/connect/TLS/auth) for STARTTLS(587) and SSL(465). Does not send emails.")
    p.add_argument("--report", action="store_true", help="Generate an outreach report from CSV + state.")
    p.add_argument("--report-out", default=str(DEFAULT_REPORT), help="Path to write outreach report (markdown).")
    p.add_argument("--exclude-generic", action="store_true",
                   help="Skip generic role-based addresses (info@, support@, etc.). This is the default for safety.")
    p.add_argument("--include-generic", action="store_true",
                   help="Include generic role-based addresses (not recommended unless you have verified a founder contact there).")
    p.add_argument("--env-file", default=str(DEFAULT_DOTENV), help="Path to .env file to load (default: ./.env).")
    p.add_argument("--no-dotenv", action="store_true", help="Do not load the .env file.")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Load .env first (does not override existing env vars). This helps when users
    # keep GMAIL_APP_PASSWORD in .env but forget to export it.
    dotenv_path = Path(args.env_file)
    if not args.no_dotenv:
        loaded = load_dotenv_file(dotenv_path, override=False)
        if loaded:
            # Never print values.
            print(f"Loaded {len(loaded)} key(s) from {dotenv_path} (existing env vars not overridden).")

    # Resolve sender after .env load (never default to a personal address).
    sender = args.sender or os.environ.get("GMAIL_ADDRESS") or os.environ.get("SENDER_EMAIL") or DEFAULT_SENDER

    # Resolve delays after .env load (CLI overrides env/default).
    delay_min = args.delay_min
    delay_max = args.delay_max
    if delay_min is None:
        delay_min = int(os.environ.get("SEND_DELAY_MIN_SECONDS", str(DEFAULT_DELAY_MIN)))
    if delay_max is None:
        delay_max = int(os.environ.get("SEND_DELAY_MAX_SECONDS", str(DEFAULT_DELAY_MAX)))

    if args.status:
        return cmd_status(args)

    if args.report:
        return cmd_report(args)

    csv_path = Path(args.csv)
    state_path = Path(args.state)
    resume_path = Path(args.resume)
    log_path = Path(args.log)

    # Safety: dry-run by default.
    do_send = bool(args.send) and not bool(args.dry_run)

    if args.diagnose:
        # Diagnose mode: no email sending. Tries to load password but does not require it.
        password = None
        try:
            password = load_password("GMAIL_APP_PASSWORD")
        except ConfigError as e:
            print(f"Password check: {e}")
            print("Continuing diagnostics without authentication.")
        host, port, mode, timeout = get_smtp_settings(args)
        # Diagnose both modes regardless of selected mode; host comes from args/env.
        return diagnose_smtp(host=host, username=sender, password=password, timeout=timeout)

    if args.limit < 1:
        print("ERROR: --limit must be >= 1", file=sys.stderr)
        return 2
    if args.limit > HARD_MAX_PER_RUN:
        print(
            f"ERROR: --limit {args.limit} exceeds the hard per-run cap of {HARD_MAX_PER_RUN}. "
            "Run multiple times to send more. This is a safety measure to avoid mass-sending.",
            file=sys.stderr,
        )
        return 2
    if delay_min < 0 or delay_max < 0 or delay_max < delay_min:
        print("ERROR: invalid delay settings.", file=sys.stderr)
        return 2

    rows = load_rows(csv_path)
    state = load_state(state_path)

    # Test-email mode: send a single test message (not from CSV).
    test_target = args.test_email.strip() if args.test_email else None
    if args.test_self:
        test_target = sender
    if test_target:
        if not is_valid_email(test_target):
            print(f"ERROR: invalid test email address: {test_target}", file=sys.stderr)
            return 2
        subject = "Test email - outreach sender"
        body = (
            "This is a test message from send_emails.py.\n\n"
            "If you received this, SMTP configuration and authentication worked.\n"
        )
        msg = build_message(sender=sender, to_email=test_target, subject=subject, body=body, resume_path=resume_path)
        if not do_send:
            print("DRY RUN: would send test email")
            print(f"  To: {test_target}")
            print(f"  Subject: {subject}")
            print(f"  Attachment: {resume_path.name}")
            print("No email was sent.")
            return 0

        # Real send path for test email.
        if not sender or not is_valid_email(sender):
            print("CONFIG ERROR: sender email is required (--sender or GMAIL_ADDRESS/SENDER_EMAIL).", file=sys.stderr)
            return 2
        try:
            password = load_password(os.environ.get("SMTP_PASSWORD_ENV", "GMAIL_APP_PASSWORD"))
        except ConfigError as e:
            print(f"CONFIG ERROR: {e}", file=sys.stderr)
            return 2
        print(f"Password: {password_metadata(password)}")
        host, port, mode, timeout = get_smtp_settings(args)
        print(f"Connecting to {host}:{port} ({mode}, timeout={timeout}s)...")
        server = None
        try:
            server = smtp_connect_and_login(
                host=host, port=port, mode=mode, timeout=timeout,
                username=sender, password=password,
            )
            print("SMTP authentication succeeded.")
            server.send_message(msg)
            mark_state(state, test_target, status="sent", sent_at=utc_now(), subject=subject, company="(test)")
            save_state(state_path, state)
            append_send_log(log_path, {
                "timestamp": utc_now(), "company": "(test)", "to_email": test_target,
                "founder_names": "", "email_type": "test", "verification_status": "self",
                "status": "sent", "error": "", "subject": subject,
            })
            print(f"Test email sent to {test_target}")
            return 0
        except AuthError as e:
            mark_state(state, test_target, status="failed", failed_at=utc_now(), last_error=str(e), company="(test)")
            save_state(state_path, state)
            append_send_log(log_path, {
                "timestamp": utc_now(), "company": "(test)", "to_email": test_target,
                "founder_names": "", "email_type": "test", "verification_status": "self",
                "status": "failed", "error": str(e), "subject": subject,
            })
            print(f"AUTH ERROR: {e}", file=sys.stderr)
            return 1
        except Exception as e:
            mark_state(state, test_target, status="failed", failed_at=utc_now(), last_error=f"{e.__class__.__name__}: {e}", company="(test)")
            save_state(state_path, state)
            append_send_log(log_path, {
                "timestamp": utc_now(), "company": "(test)", "to_email": test_target,
                "founder_names": "", "email_type": "test", "verification_status": "self",
                "status": "failed", "error": f"{e.__class__.__name__}: {e}", "subject": subject,
            })
            print(f"ERROR: {e.__class__.__name__}: {e}", file=sys.stderr)
            return 1
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    try:
                        server.close()
                    except Exception:
                        pass

    # Normal mode: select pending rows.
    candidates: List[Tuple[int, dict]] = []
    seen_in_run = set()
    skipped_generic = 0
    for idx, row in enumerate(rows):
        email = normalize_email(row.get("to_email", ""))
        reason = should_skip(row, state)
        if reason:
            continue
        if email in seen_in_run:
            mark_state(state, email, status="skipped", last_error="duplicate recipient in CSV", skipped_at=utc_now())
            continue
        # Default: skip generic role-based inboxes for safety. Use --include-generic to override.
        exclude_generic = True if not args.include_generic else False
        if args.exclude_generic:
            exclude_generic = True
        if exclude_generic and row_is_generic(row):
            skipped_generic += 1
            continue
        seen_in_run.add(email)
        candidates.append((idx, row))

    # Prioritize personal/founder contacts over generic role-based addresses.
    candidates.sort(key=lambda t: (row_priority(t[1]), t[0]))
    candidates = candidates[: args.limit]

    print(format_summary(state, rows))
    print(f"Mode: {'SEND' if do_send else 'DRY RUN'}")
    print(f"Selected for this run: {len(candidates)} (limit {args.limit}, hard cap {HARD_MAX_PER_RUN})")
    if skipped_generic:
        print(f"Skipped generic role-based addresses: {skipped_generic} (default safety behavior; pass --include-generic to include them).")
    # Show classification summary for selection.
    if candidates:
        by_type: Dict[str, int] = {}
        for _, r in candidates:
            t = row_email_type(r)
            by_type[t] = by_type.get(t, 0) + 1
        print("Selected email types: " + ", ".join(f"{k}={v}" for k, v in sorted(by_type.items())))

    if not candidates:
        print("Nothing to do (no pending emails selected).")
        save_state(state_path, state)
        return 0

    # Dry-run: show plan only.
    if not do_send:
        for _, row in candidates:
            et = row_email_type(row)
            vs = row.get("verification_status", "") or "unverified"
            print(f"- WOULD SEND: {row.get('company','?')} <{row.get('to_email','?')}> | type={et} | verification={vs} | {row.get('subject','')}")
        print("No emails were sent. Use --send to actually send.")
        print("Recommended: run --diagnose and then send one --test-self --send before bulk sending.")
        save_state(state_path, state)
        return 0

    # Real send path.
    if not sender or not is_valid_email(sender):
        print("CONFIG ERROR: sender email is required (--sender or GMAIL_ADDRESS/SENDER_EMAIL).", file=sys.stderr)
        return 2
    try:
        password = load_password(os.environ.get("SMTP_PASSWORD_ENV", "GMAIL_APP_PASSWORD"))
    except ConfigError as e:
        print(f"CONFIG ERROR: {e}", file=sys.stderr)
        return 2

    # Show safe metadata only.
    print(f"Password: {password_metadata(password)}")
    host, port, mode, timeout = get_smtp_settings(args)
    print(f"Connecting to {host}:{port} ({mode}, timeout={timeout}s)...")
    print("Safety: send a test to yourself first (--test-self --send). Bulk send is limited and rate-delayed.")

    server = None
    sent_count = 0
    failed_count = 0
    try:
        try:
            server = smtp_connect_and_login(
                host=host, port=port, mode=mode, timeout=timeout,
                username=sender, password=password,
            )
        except AuthError as e:
            # Mark nothing as sent; record auth failure at run level.
            print(f"AUTH ERROR: {e}", file=sys.stderr)
            # Save state unchanged except maybe a run note; do not mark rows as failed due to creds.
            save_state(state_path, state)
            return 1
        except Exception as e:
            print(f"CONNECTION ERROR: {e.__class__.__name__}: {e}", file=sys.stderr)
            save_state(state_path, state)
            return 1

        print("SMTP authentication succeeded. Starting sends...")

        for i, (row_index, row) in enumerate(candidates, start=1):
            to_email = normalize_email(row.get("to_email", ""))
            subject = (row.get("subject") or "").strip()
            body = (row.get("body") or "")
            company = (row.get("company") or "").strip()
            founder_names = row.get("founder_names") or row.get("founders") or ""

            # Final pre-send guard.
            reason = should_skip(row, state)
            if reason:
                print(f"[{i}/{len(candidates)}] SKIP {company} <{to_email}>: {reason}")
                continue

            msg = build_message(
                sender=sender,
                to_email=to_email,
                subject=subject,
                body=body,
                resume_path=resume_path,
            )

            # Mark as in-progress before attempting.
            mark_state(state, to_email, status="sending", company=company, subject=subject, started_at=utc_now())
            save_state(state_path, state)

            try:
                send_with_retries(server=server, msg=msg, max_retries=max(0, args.max_retries))
            except smtplib.SMTPAuthenticationError as e:
                # Should be rare after login, but stop immediately.
                err = f"SMTP auth error during send: {getattr(e, 'smtp_code', '')} {getattr(e, 'smtp_error', '')}"
                mark_state(state, to_email, status="failed", failed_at=utc_now(), last_error=err)
                row["status"] = "failed"
                save_state(state_path, state)
                write_rows(csv_path, rows)
                append_send_log(log_path, {
                    "timestamp": utc_now(), "company": company, "to_email": to_email,
                    "founder_names": founder_names, "email_type": row_email_type(row),
                    "verification_status": row.get("verification_status", ""),
                    "status": "failed", "error": err, "subject": subject,
                })
                print(f"[{i}/{len(candidates)}] AUTH ERROR for {company} <{to_email}>: {err}", file=sys.stderr)
                print("Stopping immediately due to authentication error.", file=sys.stderr)
                failed_count += 1
                return 1
            except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, OSError) as e:
                err = f"{e.__class__.__name__}: {e}"
                mark_state(state, to_email, status="failed", failed_at=utc_now(), last_error=err)
                row["status"] = "failed"
                failed_count += 1
                save_state(state_path, state)
                write_rows(csv_path, rows)
                append_send_log(log_path, {
                    "timestamp": utc_now(), "company": company, "to_email": to_email,
                    "founder_names": founder_names, "email_type": row_email_type(row),
                    "verification_status": row.get("verification_status", ""),
                    "status": "failed", "error": err, "subject": subject,
                })
                print(f"[{i}/{len(candidates)}] FAILED (connection): {company} <{to_email}>: {err}", file=sys.stderr)
                # Connection dropped; stop to avoid confusing state.
                print("Stopping due to connection error. Re-run after checking network/SMTP.", file=sys.stderr)
                return 1
            except Exception as e:
                err = f"{e.__class__.__name__}: {e}"
                mark_state(state, to_email, status="failed", failed_at=utc_now(), last_error=err)
                row["status"] = "failed"
                failed_count += 1
                save_state(state_path, state)
                write_rows(csv_path, rows)
                append_send_log(log_path, {
                    "timestamp": utc_now(), "company": company, "to_email": to_email,
                    "founder_names": founder_names, "email_type": row_email_type(row),
                    "verification_status": row.get("verification_status", ""),
                    "status": "failed", "error": err, "subject": subject,
                })
                print(f"[{i}/{len(candidates)}] FAILED: {company} <{to_email}>: {err}", file=sys.stderr)
                # Continue to next for non-auth, non-connection errors (e.g. recipient refused).
                continue

            # Success.
            mark_state(state, to_email, status="sent", sent_at=utc_now(), last_error=None, company=company, subject=subject)
            row["status"] = "sent"
            sent_count += 1
            save_state(state_path, state)
            write_rows(csv_path, rows)
            append_send_log(log_path, {
                "timestamp": utc_now(), "company": company, "to_email": to_email,
                "founder_names": founder_names, "email_type": row_email_type(row),
                "verification_status": row.get("verification_status", ""),
                "status": "sent", "error": "", "subject": subject,
            })
            print(f"[{i}/{len(candidates)}] SENT: {company} <{to_email}>")

            # Delay between sends (skip after last).
            if i < len(candidates):
                delay = random.uniform(delay_min, delay_max) if delay_max > delay_min else float(delay_min)
                if delay > 0:
                    print(f"  waiting {delay:.0f}s before next send...")
                    time.sleep(delay)

    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                try:
                    server.close()
                except Exception:
                    pass

    save_state(state_path, state)
    write_rows(csv_path, rows)
    print(f"Done. Sent: {sent_count}. Failed: {failed_count}.")
    print(format_summary(state, rows))
    return 0 if failed_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
