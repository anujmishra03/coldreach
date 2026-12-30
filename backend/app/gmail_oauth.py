"""Gmail OAuth 2.0 authorization, token exchange, revocation, and best-effort reply detection."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Any
from urllib.parse import urlencode

import httpx

from backend.app.config import get_settings
from backend.app.email_sender import AuthFailure, valid_google_access_token
from backend.app.schemas import normalize_email

AUTH_BASE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"

_pending_lock = threading.Lock()
_pending_tokens: dict[str, dict[str, Any]] = {}


class OAuthConfigError(RuntimeError):
    """Google OAuth client is not configured."""


def _sign(payload: str) -> str:
    key = get_settings().resolved_secret_key.encode()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def create_state(user_id: str) -> str:
    payload = json.dumps({
        "uid": user_id,
        "exp": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
        "nonce": base64.urlsafe_b64encode(__import__("os").urandom(9)).decode(),
    }, separators=(",", ":"))
    encoded = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"{encoded}.{_sign(encoded)[:32]}"


def verify_state(state: str, user_id: str | None = None) -> dict[str, Any]:
    try:
        encoded, sig = state.split(".", 1)
    except ValueError as exc:
        raise ValueError("Invalid OAuth state.") from exc
    if not hmac.compare_digest(sig, _sign(encoded)[:32]):
        raise ValueError("Invalid OAuth state signature.")
    try:
        data = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    except Exception as exc:
        raise ValueError("Invalid OAuth state payload.") from exc
    if int(data.get("exp", 0)) < int(datetime.now(timezone.utc).timestamp()):
        raise ValueError("OAuth state expired. Please try connecting again.")
    if user_id is not None and data.get("uid") != user_id:
        raise ValueError("OAuth state does not belong to this user.")
    return data


def build_authorization_url(user_id: str) -> tuple[str, str]:
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise OAuthConfigError(
            "Gmail OAuth is not configured. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, "
            "and GOOGLE_REDIRECT_URI in your environment, or connect via SMTP instead."
        )
    state = create_state(user_id)
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": settings.google_oauth_scopes,
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    return f"{AUTH_BASE}?{urlencode(params)}", state


def exchange_code(code: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise OAuthConfigError("Gmail OAuth is not configured.")
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri": settings.google_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
    except httpx.HTTPError as exc:
        raise AuthFailure(f"Google token exchange failed: {exc.__class__.__name__}") from exc
    if resp.status_code >= 400:
        raise AuthFailure(f"Google rejected the authorization code (HTTP {resp.status_code}).")
    data = resp.json()
    if not data.get("access_token"):
        raise AuthFailure("Google did not return an access token.")
    data["expiry"] = datetime.now(timezone.utc).timestamp() + float(data.get("expires_in", 3600))
    return data


def fetch_google_email(access_token: str) -> str:
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
            if resp.status_code >= 400:
                return ""
            return normalize_email(str(resp.json().get("email", "")))
    except (httpx.HTTPError, ValueError):
        return ""


def store_pending(state: str, credentials: dict[str, Any], email_address: str) -> None:
    with _pending_lock:
        now = time.monotonic()
        stale = [k for k, v in _pending_tokens.items() if now - v["created"] > 600]
        for k in stale:
            _pending_tokens.pop(k, None)
        _pending_tokens[state] = {
            "credentials": credentials,
            "email_address": email_address,
            "created": now,
        }


def pop_pending(state: str, user_id: str) -> dict[str, Any] | None:
    verify_state(state, user_id)
    with _pending_lock:
        entry = _pending_tokens.pop(state, None)
    if not entry or time.monotonic() - entry["created"] > 600:
        return None
    return entry


def revoke_google_token(credentials: dict[str, Any]) -> None:
    token = credentials.get("refresh_token") or credentials.get("access_token")
    if not token:
        return
    try:
        with httpx.Client(timeout=15.0) as client:
            client.post(REVOKE_URL, data={"token": token})
    except httpx.HTTPError:
        # Local disconnect still succeeds; user can revoke in Google Account settings.
        pass


def detect_replies(
    credentials: dict[str, Any],
    candidate_emails: list[str],
    since: datetime | None = None,
    max_results: int = 50,
) -> list[dict[str, str]]:
    """Best-effort reply detection from the user's Gmail inbox (opt-in integration)."""
    access_token = valid_google_access_token(credentials)
    candidates = {normalize_email(e) for e in candidate_emails if e}
    if not candidates:
        return []
    query = "in:inbox"
    if since:
        query += f" after:{int(since.timestamp())}"
    try:
        with httpx.Client(timeout=25.0) as client:
            resp = client.get(
                f"{GMAIL_API}/messages",
                headers={"Authorization": f"Bearer {access_token}"},
                params={"q": query, "maxResults": min(max_results, 100)},
            )
            if resp.status_code in (401, 403):
                raise AuthFailure("Gmail reply check rejected OAuth credentials.")
            resp.raise_for_status()
            messages = resp.json().get("messages", [])
            replies = []
            for item in messages[:max_results]:
                detail = client.get(
                    f"{GMAIL_API}/messages/{item['id']}",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"format": "metadata", "metadataHeaders": ["From", "Subject", "In-Reply-To", "References"]},
                )
                if detail.status_code >= 400:
                    continue
                headers = {h["name"].lower(): h["value"] for h in detail.json().get("payload", {}).get("headers", [])}
                from_email = normalize_email(parseaddr(headers.get("from", ""))[1])
                if from_email in candidates or headers.get("in-reply-to") or headers.get("references"):
                    replies.append({
                        "provider_message_id": item["id"],
                        "from_email": from_email,
                        "subject": headers.get("subject", ""),
                    })
            return replies
    except AuthFailure:
        raise
    except httpx.HTTPError:
        return []
