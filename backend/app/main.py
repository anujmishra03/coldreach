"""FastAPI application entrypoint."""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.config import get_settings
from backend.app.database import init_db
from backend.app.deps import rate_limit_api
from backend.app.models import GeneratedEmail
from backend.app.routers import (
    analytics,
    auth,
    campaigns,
    contacts,
    drafts,
    emails,
    integrations,
    profile,
    resumes,
    unsubscribe,
)

app = FastAPI(
    title=get_settings().app_name,
    description="Multi-user AI-powered cold email outreach platform with approval-gated sending.",
    version="1.0.0",
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    # Recover any emails interrupted mid-send by a server restart (safe to retry).
    from backend.app.database import SessionLocal
    from backend.app.models import SendEvent

    with SessionLocal() as db:
        stale = db.query(GeneratedEmail).filter(GeneratedEmail.send_status == "sending").all()
        for ge in stale:
            ge.send_status = "failed"
            ge.error_message = "Interrupted by server restart; safe to retry."
            db.add(SendEvent(
                user_id=ge.user_id,
                campaign_id=ge.campaign_id,
                generated_email_id=ge.id,
                event_type="failed",
                detail="Send interrupted by restart",
            ))
        if stale:
            db.commit()


@app.get("/api/health", dependencies=[Depends(rate_limit_api)])
def health():
    return {
        "status": "ok",
        "ai_provider": settings.ai_provider,
        "ai_configured": settings.ai_configured,
        "gmail_oauth_configured": bool(settings.google_client_id and settings.google_client_secret),
    }


app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(resumes.router)
app.include_router(drafts.router)
app.include_router(contacts.router)
app.include_router(campaigns.router)
app.include_router(emails.router)
app.include_router(integrations.router)
app.include_router(analytics.router)
app.include_router(unsubscribe.router)

# Serve built frontend when present (optional for single-process deployment).
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    assets = FRONTEND_DIST / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        candidate = (FRONTEND_DIST / full_path).resolve()
        if FRONTEND_DIST.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
