"""FastAPI dependencies: DB session, authentication, rate limiting, ownership checks."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import timezone

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_db
from backend.app.models import Session as DBSession
from backend.app.models import User
from backend.app.security import hash_token

bearer_scheme = HTTPBearer(auto_error=False)

_rate_lock = threading.Lock()
_rate_windows: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def check_rate_limit(request: Request, category: str) -> None:
    settings = get_settings()
    limit = (
        settings.rate_limit_auth_per_minute
        if category == "auth"
        else settings.rate_limit_api_per_minute
    )
    if limit <= 0:
        return
    client = request.client.host if request.client else "unknown"
    key = (client, category)
    now = time.monotonic()
    with _rate_lock:
        window = _rate_windows[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a minute and try again.",
            )
        window.append(now)


def rate_limit_auth(request: Request) -> None:
    check_rate_limit(request, "auth")


def rate_limit_api(request: Request) -> None:
    check_rate_limit(request, "api")


def get_current_user(
    request: Request,
    credentials: HTTPException | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=401, detail="Authentication required.")
    token_hash = hash_token(credentials.credentials)
    session = db.query(DBSession).filter(DBSession.token_hash == token_hash).first()
    if session is None or session.revoked_at is not None:
        raise HTTPException(status_code=401, detail="Invalid or revoked session.")
    from backend.app.models import utcnow

    expires = session.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= utcnow():
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Account unavailable.")
    request.state.user_id = user.id
    return user


def get_owned(db: Session, model, object_id: str, user_id: str):
    """Fetch a user-owned record; return 404 for missing OR another user's record."""
    obj = db.get(model, object_id)
    if obj is None or getattr(obj, "user_id", None) != user_id:
        raise HTTPException(status_code=404, detail="Resource not found.")
    return obj
