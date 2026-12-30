"""Resume upload, PDF text extraction, AI/heuristic analysis, and secure retrieval."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.app.ai.service import analyze_resume, get_user_ai_provider
from backend.app.database import get_db
from backend.app.deps import get_current_user, get_owned
from backend.app.models import Resume, User
from backend.app.pdf_utils import PDFExtractionError, extract_pdf_text, validate_pdf_upload
from backend.app.routers.profile import get_or_create_profile
from backend.app.schemas import ResumeAnalysisOut, ResumeOut
from backend.app.storage import delete_user_file, save_user_file, user_file_path

router = APIRouter(prefix="/api/resumes", tags=["resumes"])


def apply_analysis_to_profile(profile, analysis: dict, overwrite: bool = False) -> None:
    """Merge grounded extracted facts into the user's profile without inventing anything."""
    scalar_map = {
        "summary": "resume_summary",
        "education": "education",
    }
    for src, dst in scalar_map.items():
        value = analysis.get(src)
        if isinstance(value, list):
            value = "\n".join(str(v) for v in value)
        if isinstance(value, str) and value.strip() and (overwrite or not getattr(profile, dst)):
            setattr(profile, dst, value.strip()[:4000])
    list_map = {
        "skills": "skills",
        "technologies": "technologies",
        "projects": "projects",
        "experience": "experience",
        "achievements": "achievements",
    }
    for src, dst in list_map.items():
        values = analysis.get(src) or []
        if not isinstance(values, list):
            continue
        existing = getattr(profile, dst) or []
        merged = list(dict.fromkeys([str(v).strip() for v in existing + values if str(v).strip()]))
        setattr(profile, dst, merged[:30])
    profile.analysis_source = "ai" if profile.analysis_source == "ai" else "heuristic"


def _run_analysis(resume: Resume, db: Session, force_ai: bool = False) -> tuple[dict, str]:
    try:
        provider = get_user_ai_provider(db, resume.user_id)
        analysis, source = analyze_resume(resume.extracted_text, provider=provider, force_provider=force_ai)
        resume.analysis_json = analysis
        resume.analysis_source = source
        resume.status = "analyzed"
        resume.error_message = ""
        db.commit()
        db.refresh(resume)
        return analysis, source
    except Exception as exc:  # pragma: no cover - defensive
        resume.status = "failed"
        resume.error_message = f"Analysis failed: {exc.__class__.__name__}"
        db.commit()
        raise HTTPException(status_code=500, detail="Resume analysis failed. You can edit your profile manually.")


@router.post("/upload", response_model=ResumeAnalysisOut, status_code=201)
async def upload_resume(
    file: UploadFile = File(...),
    apply_to_profile: bool = Form(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = await file.read()
    try:
        validate_pdf_upload(file.filename or "", data)
    except PDFExtractionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        text = extract_pdf_text(data, file.filename or "resume.pdf")
    except PDFExtractionError as exc:
        # Store the error state but still allow manual profile entry.
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    stored_name, size_bytes, sha256 = save_user_file(current_user.id, data, ".pdf")
    resume = Resume(
        user_id=current_user.id,
        original_filename=(file.filename or "resume.pdf")[:255],
        stored_filename=stored_name,
        size_bytes=size_bytes,
        sha256=sha256,
        extracted_text=text,
        status="uploaded",
    )
    db.add(resume)
    db.flush()
    analysis, source = _run_analysis(resume, db)
    if apply_to_profile:
        profile = get_or_create_profile(db, current_user)
        apply_analysis_to_profile(profile, analysis)
        db.commit()

    return ResumeAnalysisOut(
        resume=ResumeOut.model_validate(resume),
        extracted=analysis,
        source=source,
        message=(
            "Resume analyzed with AI. Please review and correct your profile."
            if source == "ai"
            else "Text extracted with local heuristics (no AI provider configured). Please review and correct your profile."
        ),
    )


@router.get("", response_model=list[ResumeOut])
def list_resumes(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [
        ResumeOut.model_validate(r)
        for r in db.query(Resume).filter(Resume.user_id == current_user.id).order_by(Resume.created_at.desc()).all()
    ]


@router.get("/{resume_id}", response_model=ResumeOut)
def get_resume(resume_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    resume = get_owned(db, Resume, resume_id, current_user.id)
    return ResumeOut.model_validate(resume)


@router.get("/{resume_id}/file")
def download_resume(resume_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    resume = get_owned(db, Resume, resume_id, current_user.id)
    try:
        path = user_file_path(current_user.id, resume.stored_filename)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="Resume file not found.") from exc
    return Response(
        content=path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{resume.original_filename}"'},
    )


@router.post("/{resume_id}/analyze", response_model=ResumeAnalysisOut)
def reanalyze_resume(
    resume_id: str,
    apply_to_profile: bool = Form(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    resume = get_owned(db, Resume, resume_id, current_user.id)
    analysis, source = _run_analysis(resume, db, force_ai=True)
    if apply_to_profile:
        profile = get_or_create_profile(db, current_user)
        apply_analysis_to_profile(profile, analysis, overwrite=True)
        db.commit()
    return ResumeAnalysisOut(
        resume=ResumeOut.model_validate(resume),
        extracted=analysis,
        source=source,
        message="Resume re-analyzed. Review your profile for accuracy.",
    )


@router.post("/{resume_id}/apply", response_model=dict)
def apply_resume(
    resume_id: str,
    overwrite: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    resume = get_owned(db, Resume, resume_id, current_user.id)
    if not resume.analysis_json:
        raise HTTPException(status_code=400, detail="This resume has not been analyzed yet.")
    profile = get_or_create_profile(db, current_user)
    apply_analysis_to_profile(profile, resume.analysis_json, overwrite=overwrite)
    db.commit()
    return {"status": "ok", "source": resume.analysis_source}


@router.delete("/{resume_id}")
def delete_resume(resume_id: str, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    resume = get_owned(db, Resume, resume_id, current_user.id)
    stored = resume.stored_filename
    db.delete(resume)
    db.commit()
    delete_user_file(current_user.id, stored)
    return {"status": "deleted"}
