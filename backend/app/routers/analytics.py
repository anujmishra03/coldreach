"""Analytics and opt-in reply detection."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.deps import get_current_user
from backend.app.email_sender import AuthFailure
from backend.app.gmail_oauth import detect_replies
from backend.app.models import Campaign, Contact, GeneratedEmail, Integration, SendEvent, User, utcnow
from backend.app.schemas import AnalyticsOut, normalize_email
from backend.app.security import decrypt_secret

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("", response_model=AnalyticsOut)
def analytics(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(GeneratedEmail).filter(GeneratedEmail.user_id == current_user.id).all()
    campaigns = db.query(Campaign).filter(Campaign.user_id == current_user.id).all()
    totals = {
        "total_contacts": db.query(Contact).filter(Contact.user_id == current_user.id).count(),
        "emails_generated": len(rows),
        "emails_approved": sum(1 for r in rows if r.approval_status == "approved"),
        "emails_rejected": sum(1 for r in rows if r.approval_status == "rejected"),
        "emails_pending_approval": sum(1 for r in rows if r.approval_status == "pending"),
        "emails_sent": sum(1 for r in rows if r.send_status in {"accepted_by_provider", "replied"}),
        "emails_failed": sum(1 for r in rows if r.send_status == "failed"),
        "emails_pending": sum(1 for r in rows if r.send_status in {"pending", "queued", "sending"}),
        "bounced": sum(1 for r in rows if r.send_status == "bounced"),
        "replied": sum(1 for r in rows if r.send_status == "replied"),
        "campaigns": len(campaigns),
    }
    per_campaign = []
    for c in campaigns:
        cr = [r for r in rows if r.campaign_id == c.id]
        per_campaign.append({
            "id": c.id,
            "name": c.name,
            "status": c.status,
            "total_contacts": len(cr),
            "generated": len(cr),
            "approved": sum(1 for r in cr if r.approval_status == "approved"),
            "pending_approval": sum(1 for r in cr if r.approval_status == "pending"),
            "accepted_by_provider": sum(1 for r in cr if r.send_status in {"accepted_by_provider", "replied"}),
            "failed": sum(1 for r in cr if r.send_status == "failed"),
            "bounced": sum(1 for r in cr if r.send_status == "bounced"),
            "replied": sum(1 for r in cr if r.send_status == "replied"),
            "pending": sum(1 for r in cr if r.send_status in {"pending", "queued", "sending"}),
        })
    return AnalyticsOut(
        totals=totals,
        campaigns=per_campaign,
        definitions={
            "accepted_by_provider": "The email provider accepted the message for processing. This is NOT proof of delivery.",
            "delivered": "Only shown when a reliable delivery signal is available (not inferred from SMTP/Gmail API acceptance).",
            "bounced": "The provider rejected the recipient address or returned a permanent recipient error.",
            "replied": "Best-effort reply match from a connected Gmail inbox, or manually recorded reply.",
        },
    )


@router.post("/detect-replies")
def check_replies(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Best-effort reply detection using the user's connected Gmail account (opt-in)."""
    integration = (
        db.query(Integration)
        .filter(
            Integration.user_id == current_user.id,
            Integration.provider == "gmail_oauth",
            Integration.status == "connected",
        )
        .first()
    )
    if not integration or not integration.encrypted_credentials:
        return {"status": "unsupported", "message": "Reply detection requires a connected Gmail OAuth account.", "replies_detected": 0}
    try:
        credentials = json.loads(decrypt_secret(integration.encrypted_credentials))
    except ValueError as exc:
        return {"status": "error", "message": str(exc), "replies_detected": 0}

    sent = (
        db.query(GeneratedEmail)
        .filter(GeneratedEmail.user_id == current_user.id, GeneratedEmail.send_status == "accepted_by_provider")
        .all()
    )
    by_email: dict[str, list[GeneratedEmail]] = {}
    for ge in sent:
        contact = db.get(Contact, ge.contact_id)
        if contact:
            by_email.setdefault(normalize_email(contact.email), []).append(ge)
    since = min((ge.sent_at for ge in sent if ge.sent_at), default=None)
    if since is None:
        since = datetime.now(timezone.utc)
    try:
        found = detect_replies(credentials, list(by_email.keys()), since=since)
    except AuthFailure as exc:
        integration.status = "error"
        integration.last_error = str(exc)[:500]
        db.commit()
        return {"status": "auth_error", "message": "Reconnect Gmail to check replies.", "replies_detected": 0}

    detected = 0
    for reply in found:
        from_email = normalize_email(reply["from_email"])
        for ge in by_email.get(from_email, []):
            if ge.send_status != "replied":
                ge.send_status = "replied"
                ge.replied_at = utcnow()
                db.add(SendEvent(user_id=current_user.id, campaign_id=ge.campaign_id, generated_email_id=ge.id, event_type="replied", detail="Detected in Gmail inbox"))
                detected += 1
    db.commit()
    return {"status": "ok", "replies_detected": detected, "note": "Heuristic inbox matching; review flagged replies."}
