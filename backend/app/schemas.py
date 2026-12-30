"""Pydantic request/response schemas with input validation and sanitization."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
URL_RE = re.compile(r"^https?://[^\s]+$")


def normalize_email(value: str) -> str:
    return (value or "").strip().lower()


def valid_email(value: str) -> bool:
    return bool(EMAIL_RE.match(normalize_email(value)))


def clean_text(value: str, max_len: int = 20_000) -> str:
    """Trim whitespace and strip control characters (preserving newlines/tabs)."""
    cleaned = "".join(ch for ch in (value or "") if ch in "\n\t" or ord(ch) >= 32)
    return cleaned.strip()[:max_len]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserRegister(BaseModel):
    email: str = Field(max_length=255)
    full_name: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("Enter a valid email address.")
        return v

    @field_validator("full_name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return clean_text(v, 150)


class UserLogin(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return normalize_email(v)


class UserOut(ORMModel):
    id: str
    email: str
    full_name: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ProfileUpdate(BaseModel):
    full_name: str = Field(default="", max_length=150)
    email_address: str = Field(default="", max_length=255)
    phone: str = Field(default="", max_length=50)
    education: str = Field(default="", max_length=4000)
    current_role: str = Field(default="", max_length=250)
    skills: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    experience: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    portfolio_url: str = Field(default="", max_length=500)
    github_url: str = Field(default="", max_length=500)
    linkedin_url: str = Field(default="", max_length=500)
    additional_info: str = Field(default="", max_length=10000)
    resume_summary: str = Field(default="", max_length=4000)
    analysis_source: str = Field(default="manual")

    @field_validator("email_address")
    @classmethod
    def check_contact_email(cls, v: str) -> str:
        v = normalize_email(v)
        if v and not valid_email(v):
            raise ValueError("Enter a valid email address.")
        return v

    @field_validator("portfolio_url", "github_url", "linkedin_url")
    @classmethod
    def check_url(cls, v: str) -> str:
        v = clean_text(v, 500)
        if v and not URL_RE.match(v):
            raise ValueError("URL must start with http:// or https://")
        return v

    @field_validator("skills", "projects", "experience", "achievements", "technologies")
    @classmethod
    def clean_list(cls, v: list[str]) -> list[str]:
        return [clean_text(item, 500) for item in v if clean_text(item, 500)]


class ProfileOut(ORMModel):
    user_id: str
    full_name: str
    email_address: str
    phone: str
    education: str
    current_role: str
    skills: list[str]
    projects: list[str]
    experience: list[str]
    achievements: list[str]
    technologies: list[str]
    portfolio_url: str
    github_url: str
    linkedin_url: str
    additional_info: str
    resume_summary: str
    analysis_source: str
    updated_at: datetime | None = None


class ResumeOut(ORMModel):
    id: str
    original_filename: str
    size_bytes: int
    extracted_text: str
    analysis_json: dict[str, Any] | None
    analysis_source: str
    status: str
    error_message: str
    created_at: datetime


class ResumeAnalysisOut(BaseModel):
    resume: ResumeOut
    extracted: dict[str, Any]
    source: str
    message: str


class DraftCreate(BaseModel):
    name: str = Field(default="My cold email", max_length=150)
    original_body: str = Field(min_length=10, max_length=20_000)
    purpose: str = Field(default="", max_length=300)
    target_job_role: str = Field(default="", max_length=200)
    tone: str = Field(default="professional", max_length=80)
    important_points: list[str] = Field(default_factory=list)
    do_not_change: list[str] = Field(default_factory=list)
    desired_length: str = Field(default="medium", max_length=40)

    @field_validator("original_body", "name", "purpose", "target_job_role", "tone")
    @classmethod
    def clean(cls, v: str) -> str:
        return clean_text(v, 20_000)


class DraftUpdate(BaseModel):
    name: str | None = None
    original_body: str | None = None
    purpose: str | None = None
    target_job_role: str | None = None
    tone: str | None = None
    important_points: list[str] | None = None
    do_not_change: list[str] | None = None
    desired_length: str | None = None


class DraftOut(ORMModel):
    id: str
    name: str
    original_body: str
    purpose: str
    target_job_role: str
    tone: str
    important_points: list[str]
    do_not_change: list[str]
    desired_length: str
    parsed_json: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class ContactCreate(BaseModel):
    company: str = Field(default="", max_length=200)
    recipient_name: str = Field(default="", max_length=150)
    email: str = Field(max_length=255)
    job_role: str = Field(default="", max_length=200)
    company_description: str = Field(default="", max_length=4000)
    additional_context: str = Field(default="", max_length=4000)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("Enter a valid email address.")
        return v


class ContactUpdate(BaseModel):
    company: str | None = None
    recipient_name: str | None = None
    email: str | None = None
    job_role: str | None = None
    company_description: str | None = None
    additional_context: str | None = None

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("Enter a valid email address.")
        return v


class ContactOut(ORMModel):
    id: str
    company: str
    recipient_name: str
    email: str
    job_role: str
    company_description: str
    additional_context: str
    source: str
    created_at: datetime


class ImportPreviewRow(BaseModel):
    row_number: int
    company: str
    recipient_name: str
    email: str
    job_role: str
    company_description: str
    additional_context: str
    valid: bool
    errors: list[str]
    warnings: list[str]
    is_duplicate: bool = False


class ImportPreviewOut(BaseModel):
    total_rows: int
    valid_rows: int
    invalid_rows: int
    duplicate_rows: int
    rows: list[ImportPreviewRow]


class ImportCommit(BaseModel):
    rows: list[ContactCreate]


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    draft_id: str | None = None
    resume_id: str | None = None
    contact_ids: list[str] = Field(default_factory=list)
    ai_provider: str = Field(default="")
    ai_model: str = Field(default="")
    tone_override: str = Field(default="")
    daily_send_limit: int = Field(default=20, ge=1, le=100)
    delay_seconds: int = Field(default=30, ge=0, le=3600)
    max_retries: int = Field(default=2, ge=0, le=5)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return clean_text(v, 150)

    @field_validator("ai_provider")
    @classmethod
    def check_provider(cls, v: str) -> str:
        if v and v not in {"openai", "anthropic", "none", "template"}:
            raise ValueError("ai_provider must be openai, anthropic, none, or template.")
        return v


class CampaignUpdate(BaseModel):
    name: str | None = None
    draft_id: str | None = None
    resume_id: str | None = None
    ai_provider: str | None = None
    ai_model: str | None = None
    tone_override: str | None = None
    daily_send_limit: int | None = Field(default=None, ge=1, le=100)
    delay_seconds: int | None = Field(default=None, ge=0, le=3600)
    max_retries: int | None = Field(default=None, ge=0, le=5)


class CampaignOut(ORMModel):
    id: str
    name: str
    status: str
    draft_id: str | None
    resume_id: str | None
    ai_provider: str
    ai_model: str
    tone_override: str
    daily_send_limit: int
    delay_seconds: int
    max_retries: int
    pause_reason: str
    created_at: datetime
    updated_at: datetime


class GeneratedEmailOut(ORMModel):
    id: str
    campaign_id: str
    contact_id: str
    recipient_name: str
    company: str
    recipient_email: str
    subject: str
    body: str
    resume_attached: bool = False
    personalization_status: str
    personalization_mode: str
    personalization_notes: str
    conservative: bool
    approval_status: str
    send_status: str
    error_message: str
    sent_at: datetime | None
    accepted_at: datetime | None
    replied_at: datetime | None


class GeneratedEmailPatch(BaseModel):
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=25_000)
    approval_status: str | None = None

    @field_validator("approval_status")
    @classmethod
    def check_approval(cls, v: str | None) -> str | None:
        if v is not None and v not in {"pending", "approved", "rejected"}:
            raise ValueError("approval_status must be pending, approved, or rejected.")
        return v


class BulkAction(BaseModel):
    email_ids: list[str] = Field(default_factory=list)
    action: str  # approve | reject | pending

    @field_validator("action")
    @classmethod
    def check_action(cls, v: str) -> str:
        if v not in {"approve", "reject", "pending"}:
            raise ValueError("action must be approve, reject, or pending.")
        return v


class SuppressionCreate(BaseModel):
    email: str
    reason: str = Field(default="manual", max_length=100)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("Enter a valid email address.")
        return v


class SmtpConfig(BaseModel):
    email_address: str
    app_password: str = Field(min_length=1, max_length=200)
    smtp_host: str = Field(default="smtp.gmail.com", max_length=255)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_mode: str = Field(default="starttls")

    @field_validator("email_address")
    @classmethod
    def check_email(cls, v: str) -> str:
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("Enter a valid email address.")
        return v

    @field_validator("smtp_mode")
    @classmethod
    def check_mode(cls, v: str) -> str:
        if v not in {"starttls", "ssl"}:
            raise ValueError("smtp_mode must be starttls or ssl.")
        return v


class IntegrationOut(ORMModel):
    provider: str
    email_address: str
    status: str
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_mode: str = "starttls"
    scopes: str = ""
    last_error: str = ""
    updated_at: datetime | None = None


class OAuthStartOut(BaseModel):
    authorization_url: str
    state: str


class AnalyticsOut(BaseModel):
    totals: dict[str, int]
    campaigns: list[dict[str, Any]]
    definitions: dict[str, str]
