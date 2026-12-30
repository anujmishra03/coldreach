"""Account integrations: Gmail OAuth 2.0, per-user SMTP, and AI provider credentials."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import send_emails as legacy_smtp
from backend.app.config import get_settings
from backend.app.database import get_db
from backend.app.deps import get_current_user, rate_limit_auth
from backend.app.gmail_oauth import (
    OAuthConfigError,
    build_authorization_url,
    exchange_code,
    fetch_google_email,
    pop_pending,
    revoke_google_token,
    store_pending,
    verify_state,
)
from backend.app.models import Integration, User, utcnow
from backend.app.schemas import IntegrationOut, SmtpConfig, clean_text
from backend.app.security import decrypt_secret, encrypt_secret

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


class AICredentials(BaseModel):
    provider: str = Field(default="none")  # none | openai | anthropic
    api_key: str = Field(default="", max_length=300)
    model: str = Field(default="", max_length=100)


class OAuthComplete(BaseModel):
    state: str


def _integration(db: Session, user_id: str, provider: str) -> Integration | None:
    return (
        db.query(Integration)
        .filter(Integration.user_id == user_id, Integration.provider == provider)
        .first()
    )


@router.get("", response_model=list[IntegrationOut])
def list_integrations(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Integration).filter(Integration.user_id == current_user.id).all()
    return [IntegrationOut.model_validate(r) for r in rows if r.provider != "ai"]


@router.get("/ai")
def ai_status(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = get_settings()
    user_row = _integration(db, current_user.id, "ai")
    configured = bool(user_row and user_row.status == "connected") or settings.ai_configured
    return {
        "server_provider": settings.ai_provider,
        "server_configured": settings.ai_configured,
        "user_provider": (json.loads(decrypt_secret(user_row.encrypted_credentials)).get("provider") if user_row and user_row.encrypted_credentials else "none"),
        "user_configured": bool(user_row and user_row.status == "connected"),
        "effective_configured": configured,
        "fallback_mode": "conservative template personalization" if not configured else "AI with grounded fallback",
    }


@router.put("/ai")
def save_ai_credentials(
    payload: AICredentials,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.provider not in {"none", "openai", "anthropic"}:
        raise HTTPException(status_code=400, detail="provider must be none, openai, or anthropic.")
    row = _integration(db, current_user.id, "ai")
    if payload.provider == "none" or not payload.api_key.strip():
        if row:
            row.status = "disconnected"
            row.encrypted_credentials = ""
        creds = {"provider": "none", "api_key": "", "model": ""}
    else:
        creds = {
            "provider": payload.provider,
            "api_key": payload.api_key.strip(),
            "model": clean_text(payload.model, 100),
        }
        if row is None:
            row = Integration(user_id=current_user.id, provider="ai")
            db.add(row)
        row.encrypted_credentials = encrypt_secret(json.dumps(creds))
        row.status = "connected"
    row.updated_at = utcnow()
    db.commit()
    return {"status": "ok", "provider": creds["provider"], "configured": creds["provider"] != "none"}


@router.post("/smtp", response_model=IntegrationOut, status_code=201)
def connect_smtp(
    payload: SmtpConfig,
    verify: bool = True,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    password = "".join(payload.app_password.split())
    if len(password) < settings.min_password_length:
        raise HTTPException(
            status_code=400,
            detail=f"App password must be at least {settings.min_password_length} characters after removing spaces. "
            "Enable 2-Step Verification and create a Google App Password at https://myaccount.google.com/apppasswords.",
        )
    if verify:
        try:
            server = legacy_smtp.smtp_connect_and_login(
                host=payload.smtp_host,
                port=payload.smtp_port,
                mode=payload.smtp_mode,
                timeout=settings.smtp_timeout,
                username=payload.email_address,
                password=password,
            )
            try:
                server.quit()
            except Exception:
                server.close()
        except legacy_smtp.AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"SMTP connection failed: {exc.__class__.__name__}") from exc

    row = _integration(db, current_user.id, "smtp")
    if row is None:
        row = Integration(user_id=current_user.id, provider="smtp")
        db.add(row)
    row.email_address = payload.email_address
    row.smtp_host = payload.smtp_host
    row.smtp_port = payload.smtp_port
    row.smtp_mode = payload.smtp_mode
    row.status = "connected"
    row.last_error = ""
    row.encrypted_credentials = encrypt_secret(json.dumps({"app_password": password}))
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return IntegrationOut.model_validate(row)


@router.delete("/smtp")
def disconnect_smtp(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _integration(db, current_user.id, "smtp")
    if row:
        db.delete(row)
        db.commit()
    return {"status": "disconnected"}


@router.get("/gmail/start")
def gmail_start(current_user: User = Depends(get_current_user)):
    try:
        url, state = build_authorization_url(current_user.id)
    except OAuthConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"authorization_url": url, "state": state}


@router.get("/gmail/callback", response_class=HTMLResponse, dependencies=[Depends(rate_limit_auth)])
def gmail_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    """Google redirects here without an Authorization header; tokens are buffered briefly
    and attached to the authenticated user when they call /gmail/complete with the state."""
    if error:
        return HTMLResponse("<h2>Gmail connection cancelled</h2><p>You can close this window.</p>", status_code=400)
    if not code or not state:
        return HTMLResponse("<h2>Invalid Gmail callback</h2>", status_code=400)
    try:
        verify_state(state)
        tokens = exchange_code(code)
        email_address = fetch_google_email(tokens.get("access_token", "")) or tokens.get("email", "")
        store_pending(state, tokens, email_address)
    except Exception as exc:
        return HTMLResponse(
            f"<h2>Gmail authentication failed</h2><p>{exc.__class__.__name__}. Please try again.</p>",
            status_code=400,
        )
    return HTMLResponse(
        "<html><body style='font-family:system-ui;padding:40px'>"
        "<h2>Gmail authorization received</h2>"
        "<p>You can close this window and return to the app to finish connecting.</p>"
        "<script>if(window.opener){window.opener.postMessage({type:'gmail_oauth_connected'}, '*');}</script>"
        "</body></html>"
    )


@router.post("/gmail/complete", response_model=IntegrationOut)
def gmail_complete(
    payload: OAuthComplete,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        entry = pop_pending(payload.state, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not entry:
        raise HTTPException(status_code=400, detail="OAuth state expired or invalid. Start the connection again.")
    settings = get_settings()
    row = _integration(db, current_user.id, "gmail_oauth")
    if row is None:
        row = Integration(user_id=current_user.id, provider="gmail_oauth")
        db.add(row)
    row.email_address = entry["email_address"]
    row.encrypted_credentials = encrypt_secret(json.dumps(entry["credentials"]))
    row.scopes = settings.google_oauth_scopes
    row.status = "connected"
    row.last_error = ""
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return IntegrationOut.model_validate(row)


@router.post("/gmail/disconnect")
def gmail_disconnect(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _integration(db, current_user.id, "gmail_oauth")
    if row and row.encrypted_credentials:
        try:
            revoke_google_token(json.loads(decrypt_secret(row.encrypted_credentials)))
        except ValueError:
            pass
        db.delete(row)
        db.commit()
    return {"status": "disconnected"}
