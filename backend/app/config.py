"""Application configuration — all secrets come from environment / .env (never hardcoded)."""

from __future__ import annotations

import base64
import hashlib
import os
from functools import lru_cache
from pathlib import Path

from pydantic import PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "ColdReach AI"
    environment: str = "development"
    secret_key: str = ""
    app_encryption_key: str = ""
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'platform.db'}"
    storage_dir: str = str(PROJECT_ROOT / "data" / "storage")

    session_ttl_hours: int = 72
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Uploads
    max_resume_size_mb: int = 10
    max_contacts_size_mb: int = 10
    max_resume_pages: int = 30

    # AI provider: none | openai | anthropic
    ai_provider: str = "none"
    ai_model: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_base_url: str = "https://api.anthropic.com/v1"
    ai_timeout_seconds: float = 45.0
    ai_temperature: float = 0.3

    # Gmail OAuth 2.0
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/integrations/gmail/callback"
    google_oauth_scopes: str = (
        "https://www.googleapis.com/auth/gmail.send "
        "https://www.googleapis.com/auth/gmail.readonly "
        "https://www.googleapis.com/auth/userinfo.email"
    )

    # Per-user SMTP defaults
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_mode: str = "starttls"  # starttls | ssl
    smtp_timeout: int = 30
    min_password_length: int = 15

    # Campaign sending safety
    default_daily_send_limit: int = 20
    max_daily_send_limit: int = 100
    default_delay_seconds: int = 30
    max_retries: int = 2
    unsubscribe_base_url: str = "http://localhost:8000"

    # Rate limiting (in-memory sliding window per client)
    rate_limit_auth_per_minute: int = 20
    rate_limit_api_per_minute: int = 300

    _dev_secret_key: str = PrivateAttr(default="")

    def model_post_init(self, __context) -> None:
        # Stable random dev key for the lifetime of this Settings instance.
        self._dev_secret_key = hashlib.sha256(os.urandom(32)).hexdigest()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_secret_key(self) -> str:
        if self.secret_key:
            return self.secret_key
        # Deterministic per-process fallback for local development only.
        if self.environment == "production":
            raise RuntimeError("SECRET_KEY must be set in production.")
        return self._dev_secret_key

    @property
    def resolved_encryption_key(self) -> bytes:
        """Fernet key: explicit APP_ENCRYPTION_KEY or derived from SECRET_KEY."""
        if self.app_encryption_key:
            raw = self.app_encryption_key.encode()
        else:
            raw = base64.urlsafe_b64encode(
                hashlib.sha256(self.resolved_secret_key.encode()).digest()
            )
        # Normalize to a valid 32-byte urlsafe base64 Fernet key.
        try:
            from cryptography.fernet import Fernet

            Fernet(raw)
            return raw
        except Exception as exc:  # pragma: no cover - misconfigured key
            raise RuntimeError(
                "APP_ENCRYPTION_KEY must be a valid 32-byte urlsafe base64 Fernet key."
            ) from exc

    @property
    def ai_configured(self) -> bool:
        if self.ai_provider == "openai":
            return bool(self.openai_api_key)
        if self.ai_provider == "anthropic":
            return bool(self.anthropic_api_key)
        return False


@lru_cache
def get_settings() -> Settings:
    return Settings()
