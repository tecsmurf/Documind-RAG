"""
Application settings
====================

Environment-aware configuration (development / testing / production).

Production refuses to start when it is misconfigured: weak or default
SECRET_KEY, DEBUG enabled, missing GOOGLE_API_KEY / DATABASE_URL, or no exact
ALLOWED_ORIGINS. Errors name the offending variable but never print its value.
"""
import os
from functools import cached_property
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Known placeholder/default secrets that must never be used in production.
_WEAK_SECRETS = {
    "",
    "dev-secret-key-change-in-production",
    "docker-dev-secret",
    "random-string",
    "secret",
    "changeme",
    "change-me",
    "your-secret-key",
}
_MIN_SECRET_LENGTH = 32

_DEV_ORIGIN_REGEX = r"http://(localhost|127\.0\.0\.1)(:\d+)?"


def _default_environment() -> str:
    # Render sets RENDER=true on every service. Defaulting to production there
    # means a forgotten ENVIRONMENT variable fails closed, not open.
    return "production" if os.getenv("RENDER") else "development"


class ConfigError(RuntimeError):
    """Raised at startup when configuration is unsafe or incomplete."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=True)

    APP_NAME: str = "DocuMind"
    ENVIRONMENT: Literal["development", "testing", "production"] = Field(default_factory=_default_environment)
    DEBUG: bool = False

    # Auth
    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=60, ge=5, le=60 * 24 * 7)
    JWT_ISSUER: str = "documind"

    # Database (PostgreSQL with pgvector)
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/doc_intelligence"
    DB_SSL_VERIFY: bool = True
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5

    # Google Gemini (server-side only, never sent to the browser)
    GOOGLE_API_KEY: str = ""
    # gemini-2.0-flash was shut down by Google on 2026-06-01. Flash-Lite has the most
    # generous free-tier quota; the fallbacks are tried when a model is retired (404)
    # or out of quota (429) before any text was streamed.
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_FALLBACK_MODELS: str = "gemini-3.6-flash,gemini-2.5-flash"
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"
    EMBEDDING_DIMENSIONS: int = 3072  # gemini-embedding-001 default output size
    EMBEDDING_BATCH_SIZE: int = Field(default=20, ge=1, le=100)
    # Client-side pacing so large PDFs stay under the per-minute embedding quota
    # (the free tier counts every text in a batch). Raise these on a paid tier.
    EMBEDDING_REQUESTS_PER_MINUTE: int = Field(default=80, ge=1)
    EMBEDDING_TOKENS_PER_MINUTE: int = Field(default=25_000, ge=1000)
    # How long one embedding batch may keep waiting out 429s before giving up.
    EMBEDDING_MAX_RATE_LIMIT_WAIT_SECONDS: float = 240.0
    GEMINI_TIMEOUT_SECONDS: float = 60.0
    GEMINI_MAX_RETRIES: int = Field(default=3, ge=0, le=6)
    GEMINI_MAX_OUTPUT_TOKENS: int = 4096

    # Answer generation. The LLM sits behind app.services.llm.generate_answer();
    # LLM_PROVIDER picks the adapter ("gemini" is built in). Embeddings stay on Gemini.
    LLM_PROVIDER: str = "gemini"

    # RAG
    CHUNK_SIZE: int = Field(default=1600, ge=200, le=8000)  # characters (~400 tokens)
    CHUNK_OVERLAP: int = Field(default=200, ge=0, le=2000)  # characters
    TOP_K: int = Field(default=5, ge=1, le=20)
    # Refusal gate: passages whose cosine similarity to the question is below this
    # are ignored. If none is left, the answer is the fixed "not found" message and
    # the LLM is never called. See README "How neurodocs avoids made-up answers".
    MIN_RELEVANCE_SCORE: float = Field(default=0.55, ge=0.0, le=1.0)
    MAX_CONTEXT_CHARS: int = 16000
    MAX_HISTORY_MESSAGES: int = 10
    MAX_HISTORY_CHARS: int = 8000
    MAX_QUESTION_CHARS: int = 2000
    CHAT_TIMEOUT_SECONDS: float = 120.0

    # Upload / processing limits (Render free tier has 512 MB RAM)
    MAX_FILE_SIZE_MB: int = Field(default=10, ge=1, le=100)
    MAX_PDF_PAGES: int = 500
    MAX_DOCX_UNCOMPRESSED_MB: int = Field(default=60, ge=1, le=500)  # ZIP-bomb guard for .docx
    MAX_EXTRACTED_CHARS: int = 2_000_000
    MAX_CHUNKS_PER_DOCUMENT: int = 1500
    MAX_DOCUMENTS_PER_USER: int = 50
    PROCESSING_TIMEOUT_SECONDS: float = 1800.0  # whole pipeline, incl. quota waits
    EXTRACTION_TIMEOUT_SECONDS: float = 300.0
    MAX_CONCURRENT_INGESTIONS: int = 2

    # Password reset
    # Where reset links point. Defaults to the first ALLOWED_ORIGINS entry.
    FRONTEND_URL: str = ""
    PASSWORD_RESET_TOKEN_MINUTES: int = Field(default=30, ge=5, le=24 * 60)

    # Outgoing email (password reset). EMAIL_PROVIDER picks the sender:
    #   resend → RESEND_API_KEY + EMAIL_FROM
    #   smtp   → SMTP_HOST (+ SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, SMTP_SECURITY) + EMAIL_FROM
    #   console → prints the email to the server log (development only)
    #   empty  → "console" outside production; in production no email is sent and a warning is logged.
    EMAIL_PROVIDER: Literal["", "console", "smtp", "resend"] = ""
    EMAIL_FROM: str = ""  # e.g. "neurodocs <no-reply@yourdomain.com>"
    RESEND_API_KEY: str = ""
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_SECURITY: Literal["starttls", "ssl", "none"] = "starttls"
    EMAIL_TIMEOUT_SECONDS: float = 15.0

    # CORS: comma-separated exact origins, e.g. https://documind.vercel.app
    ALLOWED_ORIGINS: str = ""

    # Rate limiting. REDIS_URL switches to a shared Redis bucket store.
    REDIS_URL: str = ""
    WEB_CONCURRENCY: int = 1
    TRUSTED_PROXY_HOPS: int = Field(default=1, ge=0, le=5)
    RATE_LIMIT_ENABLED: bool = True
    LOGIN_RATE_CAPACITY: int = 50
    LOGIN_RATE_REFILL_SECONDS: float = 1.2
    LOGIN_IP_RATE_CAPACITY: int = 100
    LOGIN_IP_RATE_REFILL_SECONDS: float = 1.2
    REGISTER_RATE_CAPACITY: int = 5
    REGISTER_RATE_REFILL_SECONDS: float = 720.0  # 5 per hour per IP
    UPLOAD_RATE_CAPACITY: int = 10
    UPLOAD_RATE_REFILL_SECONDS: float = 120.0  # ~30 per hour per user
    CHAT_RATE_CAPACITY: int = 20
    CHAT_RATE_REFILL_SECONDS: float = 6.0  # 10 per minute sustained
    CONVERSATION_RATE_CAPACITY: int = 30
    CONVERSATION_RATE_REFILL_SECONDS: float = 10.0
    FORGOT_PASSWORD_IP_RATE_CAPACITY: int = 5
    FORGOT_PASSWORD_IP_RATE_REFILL_SECONDS: float = 720.0  # 5 per hour per IP
    FORGOT_PASSWORD_EMAIL_RATE_CAPACITY: int = 3
    FORGOT_PASSWORD_EMAIL_RATE_REFILL_SECONDS: float = 1200.0  # 3 emails per hour per address
    RESET_PASSWORD_IP_RATE_CAPACITY: int = 10
    RESET_PASSWORD_IP_RATE_REFILL_SECONDS: float = 60.0

    @field_validator(
        "DATABASE_URL", "SECRET_KEY", "GOOGLE_API_KEY", "ALLOWED_ORIGINS", "REDIS_URL",
        "FRONTEND_URL", "EMAIL_FROM", "RESEND_API_KEY", "SMTP_HOST", "SMTP_USERNAME",
    )
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def max_file_size_bytes(self) -> int:
        return self.MAX_FILE_SIZE_MB * 1024 * 1024

    @cached_property
    def chat_models(self) -> list[str]:
        models = [self.GEMINI_MODEL.strip()] + [m.strip() for m in self.GEMINI_FALLBACK_MODELS.split(",")]
        return list(dict.fromkeys(m for m in models if m))

    @cached_property
    def allowed_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]

    @property
    def frontend_url(self) -> str:
        url = self.FRONTEND_URL.rstrip("/")
        if url:
            return url
        if self.allowed_origins:
            return self.allowed_origins[0]
        return "" if self.is_production else "http://localhost:5173"

    @property
    def email_provider(self) -> str:
        """The sender actually used: '' means email is not configured."""
        if self.EMAIL_PROVIDER:
            return self.EMAIL_PROVIDER
        return "" if self.is_production else "console"

    @property
    def allowed_origin_regex(self) -> str | None:
        # Localhost is only trusted outside production.
        return None if self.is_production else _DEV_ORIGIN_REGEX

    def validate_for_startup(self) -> None:
        """Fail fast on unsafe configuration. Never includes secret values."""
        problems: list[str] = []
        if self.is_production:
            if self.DEBUG:
                problems.append("DEBUG must be false in production.")
            if self.SECRET_KEY in _WEAK_SECRETS or len(self.SECRET_KEY) < _MIN_SECRET_LENGTH:
                problems.append(
                    f"SECRET_KEY is missing, a known default, or shorter than {_MIN_SECRET_LENGTH} characters. "
                    "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
                )
            if not self.GOOGLE_API_KEY:
                problems.append("GOOGLE_API_KEY is required in production.")
            if not os.getenv("DATABASE_URL"):
                problems.append("DATABASE_URL must be set explicitly in production.")
            if not self.allowed_origins:
                problems.append("ALLOWED_ORIGINS must list the exact frontend origin(s) in production.")
            for origin in self.allowed_origins:
                if "*" in origin or not origin.startswith("https://"):
                    problems.append("ALLOWED_ORIGINS entries must be exact https:// origins (no wildcards).")
                    break
            if self.WEB_CONCURRENCY > 1 and not self.REDIS_URL:
                problems.append(
                    "WEB_CONCURRENCY > 1 needs REDIS_URL so rate limits are shared between workers."
                )
            if self.EMAIL_PROVIDER == "console":
                problems.append("EMAIL_PROVIDER=console would write reset links to the log; use resend or smtp.")
            if self.FRONTEND_URL and not self.FRONTEND_URL.startswith("https://"):
                problems.append("FRONTEND_URL must be an https:// URL in production.")
            if not self.DB_SSL_VERIFY:
                problems.append("DB_SSL_VERIFY must stay enabled in production.")
        if self.EMAIL_PROVIDER == "resend" and not (self.RESEND_API_KEY and self.EMAIL_FROM):
            problems.append("EMAIL_PROVIDER=resend needs RESEND_API_KEY and EMAIL_FROM.")
        if self.EMAIL_PROVIDER == "smtp" and not (self.SMTP_HOST and self.EMAIL_FROM):
            problems.append("EMAIL_PROVIDER=smtp needs SMTP_HOST and EMAIL_FROM.")
        if self.CHUNK_OVERLAP >= self.CHUNK_SIZE:
            problems.append("CHUNK_OVERLAP must be smaller than CHUNK_SIZE.")
        if problems:
            raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(problems))


settings = Settings()
