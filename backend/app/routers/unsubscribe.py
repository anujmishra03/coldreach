"""Public one-click unsubscribe endpoint backed by signed tokens and suppression list."""

from __future__ import annotations

import hashlib
import hmac

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_db
from backend.app.models import Contact, GeneratedEmail, Suppression

router = APIRouter(tags=["unsubscribe"])


def _unsub_pair(token: str, db: Session) -> tuple[str, str]:
    key = get_settings().resolved_secret_key.encode()
    for user_id, email in db.query(Contact.user_id, Contact.email).all():
        candidate = hmac.new(key, f"{user_id}:{email}".encode(), hashlib.sha256).hexdigest()[:24]
        if hmac.compare_digest(candidate, token):
            return user_id, email
    raise HTTPException(status_code=400, detail="Invalid or expired unsubscribe link.")


@router.post("/api/unsubscribe")
def unsubscribe(token: str, db: Session = Depends(get_db)):
    user_id, email = _unsub_pair(token, db)
    if not db.query(Suppression).filter(Suppression.user_id == user_id, Suppression.email == email).first():
        db.add(Suppression(user_id=user_id, email=email, reason="unsubscribed"))
        db.commit()
    # Never send any pending emails to an unsubscribed address.
    rows = (
        db.query(GeneratedEmail)
        .filter(GeneratedEmail.user_id == user_id, GeneratedEmail.send_status.in_(["pending", "queued"]))
        .all()
    )
    for ge in rows:
        contact = db.get(Contact, ge.contact_id)
        if contact and contact.email == email:
            ge.send_status = "skipped"
            ge.error_message = "Unsubscribed"
    db.commit()
    return {"status": "unsubscribed"}


@router.get("/api/unsubscribe", response_class=HTMLResponse)
def unsubscribe_page(token: str):
    return HTMLResponse(
        "<html><body style='font-family:system-ui;padding:40px'>"
        "<h2>Unsubscribe</h2><p>Click below to stop receiving outreach emails from this sender.</p>"
        f"<form method='post' action='/api/unsubscribe?token={token}'>"
        "<button type='submit' style='padding:10px 16px'>Unsubscribe me</button></form>"
        "</body></html>"
    )
