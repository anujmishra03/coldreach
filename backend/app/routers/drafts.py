"""Custom cold email draft input and structured parsing."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.ai.service import get_user_ai_provider, parse_cold_email
from backend.app.database import get_db
from backend.app.deps import get_current_user, get_owned
from backend.app.models import ColdEmailDraft, User
from backend.app.schemas import DraftCreate, DraftOut, DraftUpdate

router = APIRouter(prefix="/api/drafts", tags=["drafts"])


def _draft_meta(draft: ColdEmailDraft) -> dict:
    return {
        "purpose": draft.purpose,
        "target_job_role": draft.target_job_role,
        "tone": draft.tone,
        "important_points": draft.important_points or [],
        "do_not_change": draft.do_not_change or [],
        "desired_length": draft.desired_length,
    }


@router.post("", response_model=DraftOut, status_code=201)
def create_draft(payload: DraftCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    parsed, _ = parse_cold_email(payload.original_body, payload.model_dump(), get_user_ai_provider(db, current_user.id))
    draft = ColdEmailDraft(**payload.model_dump(), user_id=current_user.id, parsed_json=parsed)
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return DraftOut.model_validate(draft)


@router.post("/parse")
def parse_draft(payload: DraftCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    parsed, source = parse_cold_email(payload.original_body, payload.model_dump(), get_user_ai_provider(db, current_user.id))
    return {"parsed": parsed, "source": source}


@router.get("", response_model=list[DraftOut])
def list_drafts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        DraftOut.model_validate(d)
        for d in db.query(ColdEmailDraft)
        .filter(ColdEmailDraft.user_id == current_user.id)
        .order_by(ColdEmailDraft.updated_at.desc())
        .all()
    ]


@router.get("/{draft_id}", response_model=DraftOut)
def get_draft(draft_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return DraftOut.model_validate(get_owned(db, ColdEmailDraft, draft_id, current_user.id))


@router.put("/{draft_id}", response_model=DraftOut)
def update_draft(
    draft_id: str,
    payload: DraftUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    draft = get_owned(db, ColdEmailDraft, draft_id, current_user.id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(draft, key, value)
    parsed, _ = parse_cold_email(draft.original_body, _draft_meta(draft), get_user_ai_provider(db, current_user.id))
    draft.parsed_json = parsed
    db.commit()
    db.refresh(draft)
    return DraftOut.model_validate(draft)


@router.delete("/{draft_id}")
def delete_draft(draft_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    draft = get_owned(db, ColdEmailDraft, draft_id, current_user.id)
    db.delete(draft)
    db.commit()
    return {"status": "deleted"}
