"""Application configuration backed by environment variables."""
from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
_ON_SERVERLESS = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
_DEFAULT_DB = (
    "sqlite:////tmp/edgeledger.db"
    if _ON_SERVERLESS
    else f"sqlite:///{(BACKEND_ROOT / 'edgeledger.db').as_posix()}"
)
_DEFAULT_UPLOAD = "/tmp/edgeledger_uploads" if _ON_SERVERLESS else str(BACKEND_ROOT / "uploads")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "EdgeLedger"
    ENVIRONMENT: str = "production" if _ON_SERVERLESS else "development"
    DEBUG: bool = False

    # Security
    SECRET_KEY: str = secrets.token_urlsafe(48)
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14
    ENCRYPTION_KEY: str = ""  # Optional Fernet key; derived deterministically from SECRET_KEY if omitted in dev

    # Database (PostgreSQL in prod; SQLite default for seamless local dev; /tmp fallback on serverless)
    DATABASE_URL: str = _DEFAULT_DB

    # Redis (optional locally; automatic in-memory fallback)
    REDIS_URL: str = ""

    # CORS
    FRONTEND_URL: str = "http://localhost:3000"
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Google OAuth (optional)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:3000/auth/google/callback"

    # SMTP (optional)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@edgeledger.local"

    # LLM / AI integration (optional; statistical engine always works locally)
    LLM_PROVIDER: str = "none"  # none | openai | anthropic | gemini | openai_compatible
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_BASE_URL: str = ""

    # Market data providers (optional)
    ALPHA_VANTAGE_API_KEY: str = ""
    POLYGON_API_KEY: str = ""
    MARKET_DATA_CACHE_TTL_SECONDS: int = 300

    # MetaApi Cloud (optional — enables 1-click direct MT4/MT5 cloud login using server + login + investor password)
    METAAPI_TOKEN: str = ""
    METAAPI_DEFAULT_REGION: str = "new-york"

    # Object Storage (optional: vercel_blob | s3 | local | auto)
    STORAGE_BACKEND: str = "auto"
    ALLOW_EPHEMERAL_STORAGE: bool = False  # Refuse /tmp screenshot writes in serverless production unless explicitly overridden
    AUTO_CREATE_SCHEMA: bool = False  # Production schema changes must flow through Alembic migrations
    BLOB_READ_WRITE_TOKEN: str = ""
    S3_ENDPOINT_URL: str = ""
    S3_BUCKET: str = ""
    S3_REGION: str = "us-east-1"
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""
    S3_PREFIX: str = "edgeledger/"

    # Background jobs
    JOB_MAX_RETRIES: int = 3
    CRON_SECRET: str = ""

    # Stripe billing (test or live mode; optional)
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_PRICE_PRO_MONTHLY: str = ""
    STRIPE_PRICE_PRO_YEARLY: str = ""
    STRIPE_PRICE_INSTITUTIONAL_MONTHLY: str = ""
    STRIPE_PRICE_INSTITUTIONAL_YEARLY: str = ""

    # Rate limit
    RATE_LIMIT_PER_MINUTE: int = 180

    # Uploads
    UPLOAD_DIR: str = _DEFAULT_UPLOAD
    MAX_UPLOAD_MB: int = 15

    # Default breakeven threshold in currency units
    DEFAULT_BREAKEVEN_THRESHOLD: str = "0.01"

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    def ensure_upload_dir(self) -> Path:
        path = Path(self.UPLOAD_DIR)
        path.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    # Ensure a stable SECRET_KEY is persisted for local dev restarts if not set in env
    if "SECRET_KEY" not in os.environ and not (BACKEND_ROOT / ".env").exists():
        key_file = BACKEND_ROOT / ".dev_secret"
        if key_file.exists():
            os.environ["SECRET_KEY"] = key_file.read_text(encoding="utf-8").strip()
        else:
            generated = secrets.token_urlsafe(48)
            try:
                key_file.write_text(generated, encoding="utf-8")
            except OSError:
                pass
            os.environ["SECRET_KEY"] = generated
    return Settings()
