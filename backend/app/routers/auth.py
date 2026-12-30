"""Authentication and session management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.deps import get_current_user, rate_limit_auth
from backend.app.models import Profile, User, utcnow
from backend.app.models import Session as DBSession
from backend.app.schemas import TokenOut, UserLogin, UserOut, UserRegister
from backend.app.security import (
    generate_session_token,
    hash_password,
    hash_token,
    session_expiry,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def create_session(db: Session, user: User) -> str:
    token = generate_session_token()
    db.add(DBSession(user_id=user.id, token_hash=hash_token(token), expires_at=session_expiry()))
    db.commit()
    return token


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserRegister, db: Session = Depends(get_db), _=Depends(rate_limit_auth)):
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = User(email=payload.email, full_name=payload.full_name, password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    db.add(Profile(user_id=user.id, full_name=payload.full_name, email_address=payload.email))
    token = create_session(db, user)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenOut)
def login(payload: UserLogin, db: Session = Depends(get_db), _=Depends(rate_limit_auth)):
    user = db.query(User).filter(User.email == payload.email).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled.")
    token = create_session(db, user)
    return TokenOut(access_token=token, user=UserOut.model_validate(user))


@router.post("/logout")
def logout(request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if token:
        row = db.query(DBSession).filter(
            DBSession.user_id == current_user.id,
            DBSession.token_hash == hash_token(token),
        ).first()
        if row:
            row.revoked_at = utcnow()
            db.commit()
    return {"status": "ok"}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)
