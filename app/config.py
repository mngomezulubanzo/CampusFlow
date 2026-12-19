import os
import secrets
from dataclasses import dataclass, field


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _secret() -> str:
    value = os.environ.get("SECRET_KEY")
    if value:
        return value
    if os.environ.get("ENVIRONMENT", "development") == "production":
        raise RuntimeError("SECRET_KEY must be set in production")
    return secrets.token_urlsafe(48)


@dataclass
class Settings:
    environment: str = field(default_factory=lambda: os.environ.get("ENVIRONMENT", "development"))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite:///./campusflow.db"))
    secret_key: str = field(default_factory=_secret)
    access_ttl_minutes: int = field(default_factory=lambda: _env_int("ACCESS_TTL_MINUTES", 15))
    refresh_ttl_days: int = field(default_factory=lambda: _env_int("REFRESH_TTL_DAYS", 7))
    max_failed_logins: int = field(default_factory=lambda: _env_int("MAX_FAILED_LOGINS", 5))
    lockout_minutes: int = field(default_factory=lambda: _env_int("LOCKOUT_MINUTES", 15))
    at_risk_threshold: float = field(default_factory=lambda: float(os.environ.get("AT_RISK_THRESHOLD", 50)))
    auth_rate_limit: int = field(default_factory=lambda: _env_int("AUTH_RATE_LIMIT", 20))
    auth_rate_window_seconds: int = field(default_factory=lambda: _env_int("AUTH_RATE_WINDOW_SECONDS", 60))
    cors_origins: list[str] = field(
        default_factory=lambda: [o for o in os.environ.get("CORS_ORIGINS", "").split(",") if o]
    )
    upload_dir: str = field(default_factory=lambda: os.environ.get("UPLOAD_DIR", "./uploads"))
    max_upload_bytes: int = field(default_factory=lambda: _env_int("MAX_UPLOAD_BYTES", 5_000_000))
    max_uncompressed_bytes: int = field(default_factory=lambda: _env_int("MAX_UNCOMPRESSED_BYTES", 50_000_000))
    max_pdf_pages: int = field(default_factory=lambda: _env_int("MAX_PDF_PAGES", 300))
    max_text_chars: int = field(default_factory=lambda: _env_int("MAX_TEXT_CHARS", 400_000))
    max_documents_per_user: int = field(default_factory=lambda: _env_int("MAX_DOCUMENTS_PER_USER", 100))
    ai_provider: str = field(default_factory=lambda: os.environ.get("AI_PROVIDER", "auto"))
    anthropic_api_key: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    ai_model: str = field(default_factory=lambda: os.environ.get("AI_MODEL", "claude-sonnet-5-5"))
    ai_max_tokens: int = field(default_factory=lambda: _env_int("AI_MAX_TOKENS", 1500))
    ai_daily_limit: int = field(default_factory=lambda: _env_int("AI_DAILY_LIMIT", 50))
    retrieval_top_k: int = field(default_factory=lambda: _env_int("RETRIEVAL_TOP_K", 5))
    retrieval_min_coverage: float = field(default_factory=lambda: float(os.environ.get("RETRIEVAL_MIN_COVERAGE", 0.6)))
    study_context_chars: int = field(default_factory=lambda: _env_int("STUDY_CONTEXT_CHARS", 12000))
    auto_create_tables: bool = field(default_factory=lambda: os.environ.get("AUTO_CREATE_TABLES", "1") == "1")


settings = Settings()
