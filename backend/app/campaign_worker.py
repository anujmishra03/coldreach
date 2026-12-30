"""Background campaign sending worker with approval enforcement and safety limits.

Key guarantees:
- Only user-approved emails are sent.
- A paused campaign stops before sending the next email.
- Suppression list and duplicate-send guards are checked immediately before each send.
- Provider acceptance is recorded as `accepted_by_provider`, never as `delivered`.
- Auth errors halt the run; transient failures are retried up to the campaign limit.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import SessionLocal
from backend.app.email_sender import (
    AuthFailure,
    DeliveryResult,
    send_via_gmail_api,
    send_via_smtp,
)
from backend.app.models import Campaign, Contact, GeneratedEmail, Integration, SendEvent, Suppression, utcnow
from backend.app.security import decrypt_secret, encrypt_secret
from backend.app.storage import user_file_path

logger = logging.getLogger("campaign_worker")

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="campaign")
_running_lock = threading.Lock()
_running: set[str] = set()


def unsubscribe_token(user_id: str, email: str) -> str:
    import hashlib
    import hmac

    key = get_settings().resolved_secret_key.encode()
    return hmac.new(key, f"{user_id}:{email}".encode(), hashlib.sha256).hexdigest()[:24]


def unsubscribe_url(user_id: str, email: str) -> str:
    base = get_settings().unsubscribe_base_url.rstrip("/")
    return f"{base}/api/unsubscribe?token={unsubscribe_token(user_id, email)}"


def _active_integration(db: Session, user_id: str) -> Integration | None:
    for provider in ("gmail_oauth", "smtp"):
        row = (
            db.query(Integration)
            .filter(Integration.user_id == user_id, Integration.provider == provider, Integration.status == "connected")
            .first()
        )
        if row:
            return row
    return None


def _sent_today(db: Session, user_id: str, campaign_id: str | None = None) -> int:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    q = db.query(GeneratedEmail).filter(
        GeneratedEmail.user_id == user_id,
        GeneratedEmail.sent_at >= start,
        GeneratedEmail.send_status.in_(["accepted_by_provider", "replied", "bounced"]),
    )
    if campaign_id:
        q = q.filter(GeneratedEmail.campaign_id == campaign_id)
    return q.count()


def _send_one(db: Session, campaign: Campaign, ge: GeneratedEmail, contact: Contact, integration: Integration) -> DeliveryResult:
    settings = get_settings()
    sender_email = integration.email_address
    resume_bytes = None
    resume_filename = "resume.pdf"
    if campaign.resume_id:
        from backend.app.models import Resume

        resume = db.get(Resume, campaign.resume_id)
        if resume and resume.user_id == campaign.user_id:
            try:
                path = user_file_path(campaign.user_id, resume.stored_filename)
                resume_bytes = path.read_bytes()
                resume_filename = resume.original_filename
            except (ValueError, FileNotFoundError):
                resume_bytes = None

    unsub = unsubscribe_url(campaign.user_id, contact.email)
    if integration.provider == "gmail_oauth":
        credentials = json.loads(decrypt_secret(integration.encrypted_credentials))
        try:
            return send_via_gmail_api(
                credentials=credentials,
                sender_email=sender_email,
                recipient_email=contact.email,
                subject=ge.subject,
                body=ge.body,
                html_body=None,
                resume_bytes=resume_bytes,
                resume_filename=resume_filename,
                unsubscribe_url=unsub,
            )
        finally:
            # Persist refreshed access token if Google issued a new one.
            try:
                integration.encrypted_credentials = encrypt_secret(json.dumps(credentials))
                db.commit()
            except Exception:
                db.rollback()
    return send_via_smtp(
        sender_email=sender_email,
        recipient_email=contact.email,
        subject=ge.subject,
        body=ge.body,
        html_body=None,
        resume_bytes=resume_bytes,
        resume_filename=resume_filename,
        app_password=decrypt_secret(integration.encrypted_credentials),
        smtp_host=integration.smtp_host or settings.smtp_host,
        smtp_port=integration.smtp_port or settings.smtp_port,
        smtp_mode=integration.smtp_mode or settings.smtp_mode,
        unsubscribe_url=unsub,
        max_retries=campaign.max_retries,
    )


def run_campaign(campaign_id: str) -> None:
    with _running_lock:
        if campaign_id in _running:
            return
        _running.add(campaign_id)
    try:
        _run_campaign_safe(campaign_id)
    except Exception as exc:  # pragma: no cover - defensive for background thread
        logger.error("Campaign %s worker error: %s", campaign_id, exc.__class__.__name__)
    finally:
        with _running_lock:
            _running.discard(campaign_id)


def _run_campaign_safe(campaign_id: str) -> None:
    settings = get_settings()
    with SessionLocal() as db:
        campaign = db.get(Campaign, campaign_id)
        if campaign is None or campaign.status not in {"active", "paused"}:
            return
        integration = _active_integration(db, campaign.user_id)
        if integration is None:
            campaign.status = "paused"
            campaign.pause_reason = "Connect your Gmail account or SMTP integration before sending."
            campaign.paused_at = utcnow()
            db.commit()
            return

        suppressed = {
            r[0] for r in db.query(Suppression.email).filter(Suppression.user_id == campaign.user_id).all()
        }
        pending = (
            db.query(GeneratedEmail)
            .filter(
                GeneratedEmail.campaign_id == campaign_id,
                GeneratedEmail.user_id == campaign.user_id,
                GeneratedEmail.approval_status == "approved",
                GeneratedEmail.send_status == "pending",
            )
            .order_by(GeneratedEmail.created_at)
            .all()
        )
        sent_so_far = 0
        stopped = False
        for index, ge in enumerate(pending):
            db.refresh(campaign)
            if campaign.status == "paused":
                break
            if campaign.status != "active":
                break
            if sent_so_far >= min(campaign.daily_send_limit, settings.max_daily_send_limit):
                campaign.status = "paused"
                campaign.pause_reason = "Daily sending limit reached. Resume tomorrow or raise the limit."
                campaign.paused_at = utcnow()
                db.commit()
                break
            if _sent_today(db, campaign.user_id) >= settings.max_daily_send_limit:
                campaign.status = "paused"
                campaign.pause_reason = "Account-wide daily safety cap reached."
                campaign.paused_at = utcnow()
                db.commit()
                break

            contact = db.get(Contact, ge.contact_id)
            if contact is None or contact.user_id != campaign.user_id or contact.email in suppressed:
                ge.send_status = "skipped"
                ge.error_message = "Suppress/unsubscribed contact"
                db.add(SendEvent(user_id=campaign.user_id, campaign_id=campaign_id, generated_email_id=ge.id, event_type="skipped", detail="Suppressed or missing contact"))
                db.commit()
                continue

            ge.send_status = "sending"
            ge.error_message = ""
            db.commit()

            try:
                result = _send_one(db, campaign, ge, contact, integration)
            except AuthFailure as exc:
                ge.send_status = "pending"  # do not mark sent or permanently failed due to auth
                ge.error_message = "Authentication failed; connect your account again."
                integration.status = "error"
                integration.last_error = str(exc)[:500]
                campaign.status = "paused"
                campaign.pause_reason = "Email authentication failed. Reconnect your account before resuming."
                campaign.paused_at = utcnow()
                db.add(SendEvent(user_id=campaign.user_id, campaign_id=campaign_id, generated_email_id=ge.id, event_type="auth_failure", detail=str(exc)[:300]))
                db.commit()
                stopped = True
                break

            if result.status == "accepted_by_provider":
                ge.send_status = "accepted_by_provider"
                ge.sent_at = utcnow()
                ge.accepted_at = utcnow()
                ge.provider_message_id = result.provider_message_id
                ge.error_message = ""
                sent_so_far += 1
                db.add(SendEvent(user_id=campaign.user_id, campaign_id=campaign_id, generated_email_id=ge.id, event_type="accepted_by_provider", detail="Accepted by email provider (not a delivery confirmation)"))
            else:
                ge.retry_count += 1
                if result.retryable and ge.retry_count <= campaign.max_retries:
                    ge.send_status = "pending"  # safe retry on next worker pass
                else:
                    ge.send_status = result.status
                ge.error_message = result.error[:500]
                db.add(SendEvent(user_id=campaign.user_id, campaign_id=campaign_id, generated_email_id=ge.id, event_type=result.status, detail=result.error[:300]))
            db.commit()

            if index < len(pending) - 1 and campaign.delay_seconds > 0 and not stopped:
                # Release DB connection while waiting so pause/resume API calls can proceed.
                db.expire_all()
                time.sleep(campaign.delay_seconds)

        if not stopped and campaign.status == "active":
            # All approved emails processed; campaign can be marked completed.
            remaining = (
                db.query(GeneratedEmail)
                .filter(
                    GeneratedEmail.campaign_id == campaign_id,
                    GeneratedEmail.approval_status == "approved",
                    GeneratedEmail.send_status == "pending",
                )
                .count()
            )
            if remaining == 0:
                campaign.status = "completed"
                campaign.updated_at = utcnow()
                db.commit()


def start_campaign(campaign_id: str) -> bool:
    with _running_lock:
        if campaign_id in _running:
            return False
    _executor.submit(run_campaign, campaign_id)
    return True
