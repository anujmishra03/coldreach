"""User profile management (fully user-editable, never hardcoded)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.deps import get_current_user
from backend.app.models import Profile, User
from backend.app.schemas import ProfileOut, ProfileUpdate

router = APIRouter(prefix="/api/profile", tags=["profile"])


def get_or_create_profile(db: Session, user: User) -> Profile:
    profile = db.get(Profile, user.id)
    if profile is None:
        profile = Profile(user_id=user.id, full_name=user.full_name, email_address=user.email)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.get("", response_model=ProfileOut)
def read_profile(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return ProfileOut.model_validate(get_or_create_profile(db, current_user))


@router.put("", response_model=ProfileOut)
def update_profile(
    payload: ProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = get_or_create_profile(db, current_user)
    for key, value in payload.model_dump().items():
        if key == "analysis_source" and value != "manual":
            # analysis_source is set by resume analysis, not user input.
            continue
        setattr(profile, key, value)
    db.commit()
    db.refresh(profile)
    return ProfileOut.model_validate(profile)
