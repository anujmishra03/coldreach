"""Contact address book, CSV/Excel import with preview/commit, and suppression list."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.deps import get_current_user, get_owned
from backend.app.imports import ImportError, evaluate_rows, parse_contact_file
from backend.app.models import Contact, Suppression, User
from backend.app.schemas import (
    ContactCreate,
    ContactOut,
    ContactUpdate,
    ImportCommit,
    ImportPreviewOut,
    SuppressionCreate,
    clean_text,
    normalize_email,
)

router = APIRouter(prefix="/api/contacts", tags=["contacts"])


@router.get("", response_model=list[ContactOut])
def list_contacts(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        ContactOut.model_validate(c)
        for c in db.query(Contact)
        .filter(Contact.user_id == current_user.id)
        .order_by(Contact.created_at.desc())
        .all()
    ]


@router.post("", response_model=ContactOut, status_code=201)
def create_contact(
    payload: ContactCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    if db.query(Contact).filter(Contact.user_id == current_user.id, Contact.email == payload.email).first():
        raise HTTPException(status_code=409, detail="A contact with this email already exists.")
    contact = Contact(**payload.model_dump(), user_id=current_user.id, source="manual")
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return ContactOut.model_validate(contact)


@router.put("/{contact_id}", response_model=ContactOut)
def update_contact(
    contact_id: str,
    payload: ContactUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    contact = get_owned(db, Contact, contact_id, current_user.id)
    data = payload.model_dump(exclude_unset=True)
    if "email" in data and data["email"] != contact.email:
        if db.query(Contact).filter(Contact.user_id == current_user.id, Contact.email == data["email"]).first():
            raise HTTPException(status_code=409, detail="A contact with this email already exists.")
    for key, value in data.items():
        setattr(contact, key, clean_text(value, 4000) if isinstance(value, str) else value)
    db.commit()
    db.refresh(contact)
    return ContactOut.model_validate(contact)


@router.delete("/{contact_id}")
def delete_contact(contact_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    contact = get_owned(db, Contact, contact_id, current_user.id)
    db.delete(contact)
    db.commit()
    return {"status": "deleted"}


@router.post("/import/preview", response_model=ImportPreviewOut)
async def preview_import(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = await file.read()
    try:
        rows = parse_contact_file(file.filename or "", data)
    except ImportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    existing = {
        r[0] for r in db.query(Contact.email).filter(Contact.user_id == current_user.id).all()
    }
    preview, summary = evaluate_rows(rows, existing)
    return ImportPreviewOut(rows=preview, **summary)


@router.post("/import/commit")
def commit_import(
    payload: ImportCommit,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not payload.rows:
        raise HTTPException(status_code=400, detail="No contacts selected to import.")
    existing = {
        r[0] for r in db.query(Contact.email).filter(Contact.user_id == current_user.id).all()
    }
    added, skipped = 0, 0
    seen = set()
    for row in payload.rows:
        email = normalize_email(row.email)
        if email in existing or email in seen:
            skipped += 1
            continue
        seen.add(email)
        db.add(Contact(**row.model_dump(), user_id=current_user.id, source="import"))
        added += 1
    db.commit()
    return {"added": added, "skipped": skipped}


@router.get("/suppressions")
def list_suppressions(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        {"email": s.email, "reason": s.reason, "created_at": s.created_at}
        for s in db.query(Suppression)
        .filter(Suppression.user_id == current_user.id)
        .order_by(Suppression.created_at.desc())
        .all()
    ]


@router.post("/suppressions", status_code=201)
def add_suppression(
    payload: SuppressionCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    if not db.query(Suppression).filter(
        Suppression.user_id == current_user.id, Suppression.email == payload.email
    ).first():
        db.add(Suppression(user_id=current_user.id, email=payload.email, reason=payload.reason))
        db.commit()
    return {"status": "ok", "email": payload.email}


@router.delete("/suppressions/{email}")
def remove_suppression(email: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(Suppression).filter(
        Suppression.user_id == current_user.id, Suppression.email == normalize_email(email)
    ).first()
    if row:
        db.delete(row)
        db.commit()
    return {"status": "ok"}
