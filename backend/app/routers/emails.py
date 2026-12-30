"""Generated email preview, editing, regeneration, and approval workflow."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.app.ai.service import get_user_ai_provider, personalize_email
from backend.app.database import get_db
from backend.app.deps import get_current_user, get_owned
from backend.app.models import Campaign, ColdEmailDraft, Contact, GeneratedEmail, User
from backend.app.routers.profile import get_or_create_profile
from backend.app.schemas import BulkAction, GeneratedEmailOut, GeneratedEmailPatch, clean_text

router = APIRouter(prefix="/api/emails", tags=["emails"])


def _out(db: Session, ge: GeneratedEmail) -> GeneratedEmailOut:
    contact = db.get(Contact, ge.contact_id)
    campaign = db.get(Campaign, ge.campaign_id)
    return GeneratedEmailOut(
        id=ge.id,
        campaign_id=ge.campaign_id,
        contact_id=ge.contact_id,
        recipient_name=(contact.recipient_name if contact else ""),
        company=(contact.company if contact else ""),
        recipient_email=(contact.email if contact else ""),
        subject=ge.subject,
        body=ge.body,
        resume_attached=bool(campaign and campaign.resume_id),
        personalization_status=ge.personalization_status,
        personalization_mode=ge.personalization_mode,
        personalization_notes=ge.personalization_notes,
        conservative=ge.conservative,
        approval_status=ge.approval_status,
        send_status=ge.send_status,
        error_message=ge.error_message,
        sent_at=ge.sent_at,
        accepted_at=ge.accepted_at,
        replied_at=ge.replied_at,
    )


@router.get("", response_model=list[GeneratedEmailOut])
def list_emails(
    campaign_id: str | None = Query(default=None),
    approval_status: str | None = Query(default=None),
    send_status: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(GeneratedEmail).filter(GeneratedEmail.user_id == current_user.id)
    if campaign_id:
        get_owned(db, Campaign, campaign_id, current_user.id)
        q = q.filter(GeneratedEmail.campaign_id == campaign_id)
    if approval_status:
        q = q.filter(GeneratedEmail.approval_status == approval_status)
    if send_status:
        q = q.filter(GeneratedEmail.send_status == send_status)
    return [_out(db, ge) for ge in q.order_by(GeneratedEmail.created_at).all()]


@router.get("/{email_id}", response_model=GeneratedEmailOut)
def get_email(email_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ge = get_owned(db, GeneratedEmail, email_id, current_user.id)
    return _out(db, ge)


@router.patch("/{email_id}", response_model=GeneratedEmailOut)
def patch_email(
    email_id: str,
    payload: GeneratedEmailPatch,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ge = get_owned(db, GeneratedEmail, email_id, current_user.id)
    if ge.send_status in {"accepted_by_provider", "replied", "bounced", "sending"}:
        raise HTTPException(status_code=400, detail="Already processed emails cannot be edited.")
    data = payload.model_dump(exclude_unset=True)
    changed_content = False
    if "subject" in data and data["subject"] is not None:
        new_subject = clean_text(data["subject"], 300)
        if new_subject != ge.subject:
            changed_content = True
        ge.subject = new_subject
    if "body" in data and data["body"] is not None:
        new_body = clean_text(data["body"], 25_000)
        if new_body != ge.body:
            changed_content = True
        ge.body = new_body
    if changed_content:
        ge.personalization_mode = "manual"
        ge.personalization_notes = (ge.personalization_notes + " User edited content.").strip()
    if "approval_status" in data and data["approval_status"] is not None and not changed_content:
        if data["approval_status"] == "approved" and not ge.body.strip():
            raise HTTPException(status_code=400, detail="Cannot approve an empty email.")
        ge.approval_status = data["approval_status"]
    # Require fresh approval after any content edit, even if approval was requested in the same call.
    if changed_content:
        ge.approval_status = "pending"
    db.commit()
    db.refresh(ge)
    return _out(db, ge)


@router.post("/bulk")
def bulk_action(
    payload: BulkAction,
    campaign_id: str | None = None,
    approve_all: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(GeneratedEmail).filter(GeneratedEmail.user_id == current_user.id)
    if campaign_id:
        get_owned(db, Campaign, campaign_id, current_user.id)
        q = q.filter(GeneratedEmail.campaign_id == campaign_id)
    if not approve_all:
        if not payload.email_ids:
            raise HTTPException(status_code=400, detail="Select at least one email.")
        q = q.filter(GeneratedEmail.id.in_(payload.email_ids))
    rows = q.all()
    updated = 0
    for ge in rows:
        if ge.send_status in {"accepted_by_provider", "replied", "bounced", "sending"}:
            continue
        if payload.action == "approved" or payload.action == "approve":
            if ge.body.strip():
                ge.approval_status = "approved"
                updated += 1
        else:
            ge.approval_status = payload.action
            updated += 1
    db.commit()
    return {"status": "ok", "updated": updated, "action": payload.action}


@router.post("/{email_id}/regenerate", response_model=GeneratedEmailOut)
def regenerate_email(
    email_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ge = get_owned(db, GeneratedEmail, email_id, current_user.id)
    if ge.send_status in {"accepted_by_provider", "replied", "bounced", "sending"}:
        raise HTTPException(status_code=400, detail="Already processed emails cannot be regenerated.")
    campaign = get_owned(db, Campaign, ge.campaign_id, current_user.id)
    if not campaign.draft_id:
        raise HTTPException(status_code=400, detail="Campaign has no draft attached.")
    draft = get_owned(db, ColdEmailDraft, campaign.draft_id, current_user.id)
    contact = get_owned(db, Contact, ge.contact_id, current_user.id)
    profile = get_or_create_profile(db, current_user)
    resume_facts = {}
    if campaign.resume_id:
        from backend.app.models import Resume

        resume = get_owned(db, Resume, campaign.resume_id, current_user.id)
        resume_facts = resume.analysis_json or {}

    result = personalize_email(
        profile={
            "full_name": profile.full_name or current_user.full_name,
            "email_address": profile.email_address or current_user.email,
            "phone": profile.phone,
            "education": profile.education,
            "current_role": profile.current_role,
            "skills": profile.skills or [],
            "projects": profile.projects or [],
            "experience": profile.experience or [],
            "achievements": profile.achievements or [],
            "technologies": profile.technologies or [],
            "portfolio_url": profile.portfolio_url,
            "github_url": profile.github_url,
            "linkedin_url": profile.linkedin_url,
            "additional_info": profile.additional_info,
            "resume_summary": profile.resume_summary,
        },
        draft={
            "original_body": draft.original_body,
            "purpose": draft.purpose,
            "target_job_role": draft.target_job_role,
            "tone": campaign.tone_override or draft.tone,
            "important_points": draft.important_points or [],
            "do_not_change": draft.do_not_change or [],
            "desired_length": draft.desired_length,
            "ai_provider": campaign.ai_provider,
        },
        contact={
            "recipient_name": contact.recipient_name,
            "company": contact.company,
            "email": contact.email,
            "job_role": contact.job_role,
            "company_description": contact.company_description,
            "additional_context": contact.additional_context,
        },
        resume_facts=resume_facts,
        provider=get_user_ai_provider(db, current_user.id, campaign.ai_provider),
        tone_override=campaign.tone_override,
    )
    ge.subject = clean_text(result["subject"], 300)
    ge.body = result["body"]
    ge.personalization_status = "ai_generated" if result["mode"] == "ai" else "template_fallback"
    ge.personalization_mode = result["mode"]
    ge.personalization_notes = result["personalization_notes"]
    ge.conservative = result["conservative"]
    ge.approval_status = "pending"
    db.commit()
    db.refresh(ge)
    return _out(db, ge)


@router.post("/{email_id}/retry")
def retry_email(email_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ge = get_owned(db, GeneratedEmail, email_id, current_user.id)
    if ge.send_status != "failed":
        raise HTTPException(status_code=400, detail="Only failed emails can be retried.")
    ge.send_status = "pending"
    ge.retry_count = 0
    ge.error_message = ""
    db.commit()
    return {"status": "ok"}
