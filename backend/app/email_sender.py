"""Delivery adapters: per-user SMTP (reusing send_emails.py) and Gmail OAuth API.

Success here means ONLY 'accepted by email provider' — never 'delivered'.
Credentials are never logged.
"""

from __future__ import annotations

import base64
import smtplib
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any

import httpx

import send_emails as legacy_smtp
from backend.app.config import get_settings


class AuthFailure(RuntimeError):
    """Provider rejected credentials; campaigns must stop without retrying auth."""


class DeliveryError(RuntimeError):
    """Non-authentication delivery failure."""


@dataclass
class DeliveryResult:
    status: str  # accepted_by_provider | failed | bounced
    provider_message_id: str = ""
    error: str = ""
    retryable: bool = False


def build_email_message(
    *,
    sender: str,
    to_email: str,
    subject: str,
    body: str,
    html_body: str | None = None,
    resume_bytes: bytes | None = None,
    resume_filename: str = "resume.pdf",
    unsubscribe_url: str = "",
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid()
    if unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(body or "", subtype="plain")
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    if resume_bytes:
        if not resume_bytes.startswith(b"%PDF-"):
            raise DeliveryError("Resume attachment is not a valid PDF.")
        msg.add_attachment(resume_bytes, maintype="application", subtype="pdf", filename=resume_filename)
    return msg


def _classify_smtp_error(exc: Exception) -> DeliveryResult:
    if isinstance(exc, legacy_smtp.AuthError):
        raise AuthFailure(str(exc)) from exc
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        raise AuthFailure("SMTP authentication rejected.") from exc
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return DeliveryResult("bounced", error=f"Recipient refused: {exc.__class__.__name__}")
    code = getattr(exc, "smtp_code", 0)
    if 400 <= code < 500:
        return DeliveryResult("failed", error=f"Temporary SMTP {code}", retryable=True)
    if 500 <= code < 600:
        text = str(exc).lower()
        if "mailbox unavailable" in text or "user unknown" in text or "5.1.1" in text:
            return DeliveryResult("bounced", error=f"Permanent recipient error {code}")
        return DeliveryResult("failed", error=f"Permanent SMTP {code}")
    transient = isinstance(exc, (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, TimeoutError, OSError))
    return DeliveryResult("failed", error=f"{exc.__class__.__name__}: {exc}", retryable=transient)


def send_via_smtp(
    *,
    sender_email: str,
    recipient_email: str,
    subject: str,
    body: str,
    html_body: str | None,
    resume_bytes: bytes | None,
    resume_filename: str,
    app_password: str,
    smtp_host: str,
    smtp_port: int,
    smtp_mode: str,
    unsubscribe_url: str = "",
    max_retries: int = 2,
) -> DeliveryResult:
    """Send via the user's SMTP account. Reuses send_emails.py connection/retry primitives."""
    settings = get_settings()
    if smtp_mode not in {"starttls", "ssl"}:
        raise DeliveryError("Invalid SMTP mode.")
    msg = build_email_message(
        sender=sender_email,
        to_email=recipient_email,
        subject=subject,
        body=body,
        html_body=html_body,
        resume_bytes=resume_bytes,
        resume_filename=resume_filename,
        unsubscribe_url=unsubscribe_url,
    )
    try:
        server = legacy_smtp.smtp_connect_and_login(
            host=smtp_host,
            port=smtp_port,
            mode=smtp_mode,
            timeout=settings.smtp_timeout,
            username=sender_email,
            password=app_password,
        )
    except legacy_smtp.AuthError as exc:
        raise AuthFailure(str(exc)) from exc
    except Exception as exc:
        return _classify_smtp_error(exc)

    try:
        # Reuse the existing safe retry helper for transient network/SMTP errors.
        legacy_smtp.send_with_retries(server=server, msg=msg, max_retries=max(0, max_retries))
        return DeliveryResult("accepted_by_provider", provider_message_id=msg["Message-ID"] or "")
    except Exception as exc:
        result = _classify_smtp_error(exc)
        if result.retryable and max_retries > 0:
            for attempt in range(1, max_retries + 1):
                time.sleep(min(2 * attempt, 6))
                try:
                    legacy_smtp.send_with_retries(server=server, msg=msg, max_retries=0)
                    return DeliveryResult("accepted_by_provider", provider_message_id=msg["Message-ID"] or "")
                except Exception as retry_exc:
                    result = _classify_smtp_error(retry_exc)
                    if not result.retryable:
                        break
        return result
    finally:
        try:
            server.quit()
        except Exception:
            try:
                server.close()
            except Exception:
                pass


def refresh_google_token(credentials: dict[str, Any]) -> dict[str, Any]:
    """Exchange a refresh token for a new access token; returns updated credentials dict."""
    settings = get_settings()
    if not credentials.get("refresh_token"):
        raise AuthFailure("Google OAuth refresh token is missing. Reconnect Gmail.")
    if not settings.google_client_id or not settings.google_client_secret:
        raise AuthFailure("Google OAuth client credentials are not configured on the server.")
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "refresh_token": credentials["refresh_token"],
                    "grant_type": "refresh_token",
                },
            )
            if resp.status_code in (400, 401):
                raise AuthFailure("Google rejected the refresh token. Reconnect Gmail.")
            resp.raise_for_status()
            data = resp.json()
    except AuthFailure:
        raise
    except httpx.HTTPError as exc:
        raise DeliveryError(f"Google token refresh failed: {exc.__class__.__name__}") from exc
    updated = dict(credentials)
    updated["access_token"] = data["access_token"]
    updated["expiry"] = (datetime.now(timezone.utc).timestamp() + float(data.get("expires_in", 3600)))
    return updated


def valid_google_access_token(credentials: dict[str, Any]) -> str:
    expiry = float(credentials.get("expiry") or 0)
    if not credentials.get("access_token") or expiry <= datetime.now(timezone.utc).timestamp() + 60:
        credentials = refresh_google_token(credentials)
    return credentials["access_token"]


def send_via_gmail_api(
    *,
    credentials: dict[str, Any],
    sender_email: str,
    recipient_email: str,
    subject: str,
    body: str,
    html_body: str | None,
    resume_bytes: bytes | None,
    resume_filename: str,
    unsubscribe_url: str = "",
) -> DeliveryResult:
    """Send a MIME message via Gmail API using OAuth 2.0 user credentials."""
    access_token = valid_google_access_token(credentials)
    msg = build_email_message(
        sender=sender_email,
        to_email=recipient_email,
        subject=subject,
        body=body,
        html_body=html_body,
        resume_bytes=resume_bytes,
        resume_filename=resume_filename,
        unsubscribe_url=unsubscribe_url,
    )
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                headers={"Authorization": f"Bearer {access_token}"},
                json={"raw": raw},
            )
    except httpx.HTTPError as exc:
        return DeliveryResult("failed", error=f"Gmail network error: {exc.__class__.__name__}", retryable=True)

    if resp.status_code in (401, 403):
        raise AuthFailure("Gmail API rejected OAuth credentials. Reconnect your Gmail account.")
    if resp.status_code in (429, 500, 502, 503, 504):
        return DeliveryResult("failed", error=f"Gmail temporary error {resp.status_code}", retryable=True)
    if resp.status_code >= 400:
        detail = ""
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            pass
        bounced = resp.status_code == 400 and any(
            word in detail.lower() for word in ("recipient", "invalid address", "mailbox")
        )
        return DeliveryResult("bounced" if bounced else "failed", error=f"Gmail error {resp.status_code}: {detail[:300]}")
    try:
        message_id = resp.json().get("id", "")
    except Exception:
        message_id = ""
    return DeliveryResult("accepted_by_provider", provider_message_id=message_id)
