"""Campaign creation, AI email generation, approval workflow, pause/resume, and sending."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.ai.service import get_user_ai_provider, personalize_email
from backend.app.campaign_worker import start_campaign
from backend.app.config import get_settings
from backend.app.database import get_db
from backend.app.deps import get_current_user, get_owned
from backend.app.models import (
    Campaign,
    ColdEmailDraft,
    Contact,
    GeneratedEmail,
    Resume,
    SendEvent,
    Suppression,
    User,
    utcnow,
)
from backend.app.routers.profile import get_or_create_profile
from backend.app.schemas import CampaignCreate, CampaignOut, CampaignUpdate, clean_text

logger = logging.getLogger("campaigns")
router = APIRouter(prefix="/api/campaigns", tags=["campaigns"])


def _get_campaign_assets(db: Session, campaign: Campaign, user: User):
    if not campaign.draft_id:
        raise HTTPException(status_code=400, detail="Select a cold email draft before generating emails.")
    draft = get_owned(db, ColdEmailDraft, campaign.draft_id, user.id)
    profile = get_or_create_profile(db, user)
    resume_facts = {}
    resume_path = None
    if campaign.resume_id:
        resume = get_owned(db, Resume, campaign.resume_id, user.id)
        resume_facts = resume.analysis_json or {}
        resume_path = resume.stored_filename
    return draft, profile, resume_facts, resume_path


def generate_emails_for_campaign(
    db: Session,
    campaign: Campaign,
    user: User,
    contact_ids: list[str] | None = None,
    force: bool = False,
) -> dict[str, int]:
    draft, profile, resume_facts, _ = _get_campaign_assets(db, campaign, user)
    suppressed = {r[0] for r in db.query(Suppression.email).filter(Suppression.user_id == user.id).all()}
    q = db.query(Contact).filter(Contact.user_id == user.id)
    if contact_ids:
        q = q.filter(Contact.id.in_(contact_ids))
    contacts = q.all()
    existing = {
        ge.contact_id: ge
        for ge in db.query(GeneratedEmail).filter(GeneratedEmail.campaign_id == campaign.id).all()
    }
    draft_data = {
        "original_body": draft.original_body,
        "purpose": draft.purpose,
        "target_job_role": draft.target_job_role,
        "tone": campaign.tone_override or draft.tone,
        "important_points": draft.important_points or [],
        "do_not_change": draft.do_not_change or [],
        "desired_length": draft.desired_length,
        "ai_provider": campaign.ai_provider,
    }
    profile_data = {
        "full_name": profile.full_name or user.full_name,
        "email_address": profile.email_address or user.email,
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
        "resume_summary": profile.resume_summary or resume_facts.get("summary", ""),
    }
    provider = get_user_ai_provider(db, user.id, campaign.ai_provider)
    counts = {"generated": 0, "updated": 0, "skipped": 0, "suppressed": 0}
    for contact in contacts:
        if contact.email in suppressed:
            counts["suppressed"] += 1
            continue
        existing_email = existing.get(contact.id)
        if existing_email and not force:
            counts["skipped"] += 1
            continue
        contact_data = {
            "recipient_name": contact.recipient_name,
            "company": contact.company,
            "email": contact.email,
            "job_role": contact.job_role,
            "company_description": contact.company_description,
            "additional_context": contact.additional_context,
        }
        try:
            result = personalize_email(
                profile=profile_data,
                draft=draft_data,
                contact=contact_data,
                resume_facts=resume_facts,
                provider=provider,
                tone_override=campaign.tone_override,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Personalization failed for contact %s: %s", contact.id, exc.__class__.__name__)
            counts["skipped"] += 1
            continue
        if existing_email:
            existing_email.subject = clean_text(result["subject"], 300)
            existing_email.body = result["body"]
            existing_email.personalization_status = "ai_generated" if result["mode"] == "ai" else "template_fallback"
            existing_email.personalization_mode = result["mode"]
            existing_email.personalization_notes = result["personalization_notes"]
            existing_email.conservative = result["conservative"]
            existing_email.approval_status = "pending"  # must be re-approved after regeneration
            counts["updated"] += 1
        else:
            db.add(GeneratedEmail(
                user_id=user.id,
                campaign_id=campaign.id,
                contact_id=contact.id,
                subject=clean_text(result["subject"], 300),
                body=result["body"],
                personalization_status="ai_generated" if result["mode"] == "ai" else "template_fallback",
                personalization_mode=result["mode"],
                personalization_notes=result["personalization_notes"],
                conservative=result["conservative"],
                approval_status="pending",
                send_status="pending",
            ))
            counts["generated"] += 1
    db.commit()
    return counts


@router.post("", response_model=CampaignOut, status_code=201)
def create_campaign(
    payload: CampaignCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if payload.draft_id:
        get_owned(db, ColdEmailDraft, payload.draft_id, current_user.id)
    if payload.resume_id:
        get_owned(db, Resume, payload.resume_id, current_user.id)
    for cid in payload.contact_ids:
        get_owned(db, Contact, cid, current_user.id)
    campaign = Campaign(
        user_id=current_user.id,
        **payload.model_dump(exclude={"contact_ids", "daily_send_limit"}),
        daily_send_limit=min(payload.daily_send_limit, settings.max_daily_send_limit),
    )
    db.add(campaign)
    db.flush()
    generate_emails_for_campaign(db, campaign, current_user, payload.contact_ids)
    db.refresh(campaign)
    return CampaignOut.model_validate(campaign)


@router.get("", response_model=list[CampaignOut])
def list_campaigns(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        CampaignOut.model_validate(c)
        for c in db.query(Campaign)
        .filter(Campaign.user_id == current_user.id)
        .order_by(Campaign.created_at.desc())
        .all()
    ]


@router.get("/{campaign_id}", response_model=CampaignOut)
def get_campaign(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return CampaignOut.model_validate(get_owned(db, Campaign, campaign_id, current_user.id))


@router.put("/{campaign_id}", response_model=CampaignOut)
def update_campaign(
    campaign_id: str,
    payload: CampaignUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    data = payload.model_dump(exclude_unset=True)
    for key in ("draft_id", "resume_id"):
        if data.get(key):
            model = ColdEmailDraft if key == "draft_id" else Resume
            get_owned(db, model, data[key], current_user.id)
    for key, value in data.items():
        setattr(campaign, key, clean_text(value, 150) if key == "name" and isinstance(value, str) else value)
    db.commit()
    db.refresh(campaign)
    return CampaignOut.model_validate(campaign)


@router.delete("/{campaign_id}")
def delete_campaign(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    db.delete(campaign)
    db.commit()
    return {"status": "deleted"}


@router.post("/{campaign_id}/generate")
def generate(
    campaign_id: str,
    contact_ids: list[str] | None = None,
    force: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    counts = generate_emails_for_campaign(db, campaign, current_user, contact_ids, force)
    return {"status": "ok", **counts}


@router.post("/{campaign_id}/contacts")
def add_contacts(
    campaign_id: str,
    contact_ids: list[str],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    for cid in contact_ids:
        get_owned(db, Contact, cid, current_user.id)
    counts = generate_emails_for_campaign(db, campaign, current_user, contact_ids)
    return {"status": "ok", **counts}


@router.post("/{campaign_id}/pause", response_model=CampaignOut)
def pause_campaign(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    if campaign.status not in {"active", "paused", "completed"}:
        raise HTTPException(status_code=400, detail="Only active campaigns can be paused.")
    campaign.status = "paused"
    campaign.pause_reason = "Paused by user"
    campaign.paused_at = utcnow()
    db.commit()
    db.refresh(campaign)
    return CampaignOut.model_validate(campaign)


@router.post("/{campaign_id}/resume", response_model=CampaignOut)
def resume_campaign(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    if campaign.status not in {"paused", "draft", "completed"}:
        raise HTTPException(status_code=400, detail="This campaign cannot be resumed.")
    campaign.status = "active"
    campaign.pause_reason = ""
    campaign.paused_at = None
    campaign.started_at = campaign.started_at or utcnow()
    db.commit()
    db.refresh(campaign)
    start_campaign(campaign.id)
    return CampaignOut.model_validate(campaign)


@router.post("/{campaign_id}/send")
def send_approved(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Start sending ONLY approved emails in the background."""
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    approved = (
        db.query(GeneratedEmail)
        .filter(
            GeneratedEmail.campaign_id == campaign.id,
            GeneratedEmail.approval_status == "approved",
            GeneratedEmail.send_status == "pending",
        )
        .count()
    )
    if approved == 0:
        raise HTTPException(status_code=400, detail="No approved pending emails to send.")
    campaign.status = "active"
    campaign.pause_reason = ""
    campaign.started_at = campaign.started_at or utcnow()
    db.add(SendEvent(user_id=current_user.id, campaign_id=campaign.id, event_type="send_started", detail=f"{approved} approved email(s) queued"))
    db.commit()
    started = start_campaign(campaign.id)
    return {"status": "started" if started else "already_running", "queued": approved}


@router.post("/{campaign_id}/retry-failed")
def retry_failed(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Explicitly requeue failed (non-bounced) emails after fixing the issue."""
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    rows = (
        db.query(GeneratedEmail)
        .filter(
            GeneratedEmail.campaign_id == campaign.id,
            GeneratedEmail.send_status == "failed",
            GeneratedEmail.approval_status == "approved",
        )
        .all()
    )
    for ge in rows:
        ge.send_status = "pending"
        ge.retry_count = 0
        ge.error_message = ""
    db.commit()
    return {"status": "ok", "requeued": len(rows)}


@router.get("/{campaign_id}/stats")
def campaign_stats(campaign_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    campaign = get_owned(db, Campaign, campaign_id, current_user.id)
    rows = db.query(GeneratedEmail).filter(GeneratedEmail.campaign_id == campaign.id).all()
    stats = {
        "total_contacts": len(rows),
        "generated": len(rows),
        "approved": sum(1 for r in rows if r.approval_status == "approved"),
        "rejected": sum(1 for r in rows if r.approval_status == "rejected"),
        "pending_approval": sum(1 for r in rows if r.approval_status == "pending"),
        "accepted_by_provider": sum(1 for r in rows if r.send_status in {"accepted_by_provider", "replied"}),
        "failed": sum(1 for r in rows if r.send_status == "failed"),
        "bounced": sum(1 for r in rows if r.send_status == "bounced"),
        "replied": sum(1 for r in rows if r.send_status == "replied"),
        "pending_send": sum(1 for r in rows if r.send_status == "pending"),
        "skipped": sum(1 for r in rows if r.send_status == "skipped"),
        "status": campaign.status,
    }
    return stats
