"""Application configuration loaded from environment variables."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for API and worker processes."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="local", alias="APP_ENV")
    database_url: str = Field(
        default="sqlite+aiosqlite:///./jarvis_local.db",
        alias="DATABASE_URL",
    )
    database_admin_url: str | None = Field(default=None, alias="DATABASE_ADMIN_URL")
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    auth_issuer: str = Field(default="https://auth.example.com/", alias="AUTH_ISSUER")
    auth_audience: str = Field(default="jarvis-api", alias="AUTH_AUDIENCE")
    auth_mode: str = Field(default="mock", alias="AUTH_MODE")
    allow_registration: bool = Field(default=False, alias="ALLOW_REGISTRATION")
    jwt_secret: str = Field(
        default="local-dev-only-jwt-secret-change-in-prod-min-32b",
        alias="JWT_SECRET",
    )
    access_token_ttl_seconds: int = Field(default=900, alias="ACCESS_TOKEN_TTL_SECONDS")
    refresh_token_ttl_seconds: int = Field(default=2592000, alias="REFRESH_TOKEN_TTL_SECONDS")
    ws_ticket_ttl_seconds: int = Field(default=30, alias="WS_TICKET_TTL_SECONDS")

    ai_provider: str = Field(default="mock", alias="AI_PROVIDER")
    ai_api_key: str = Field(default="replace-me", alias="AI_API_KEY")
    ai_base_url: str = Field(default="https://api.openai.com/v1", alias="AI_BASE_URL")
    ai_model: str = Field(default="gpt-4o-mini", alias="AI_MODEL")
    embedding_model: str = Field(default="model-name", alias="EMBEDDING_MODEL")
    voice_provider: str = Field(default="provider-name", alias="VOICE_PROVIDER")

    object_storage_endpoint: str = Field(
        default="http://localhost:9000",
        alias="OBJECT_STORAGE_ENDPOINT",
    )
    object_storage_bucket: str = Field(default="jarvis-local", alias="OBJECT_STORAGE_BUCKET")
    secrets_backend: str = Field(default="vault", alias="SECRETS_BACKEND")
    envelope_signing_key_ref: str = Field(
        default="secret://jarvis/envelope-signing",
        alias="ENVELOPE_SIGNING_KEY_REF",
    )
    push_credentials_ref: str = Field(
        default="secret://jarvis/fcm",
        alias="PUSH_CREDENTIALS_REF",
    )

    cors_allowed_origins: str = Field(
        default="http://localhost:1420,http://localhost:8081",
        alias="CORS_ALLOWED_ORIGINS",
    )
    default_monthly_budget: str = Field(default="25.00", alias="DEFAULT_MONTHLY_BUDGET")
    default_per_task_budget: str = Field(default="1.00", alias="DEFAULT_PER_TASK_BUDGET")

    sentry_dsn: str = Field(default="", alias="SENTRY_DSN")
    otel_exporter_otlp_endpoint: str = Field(default="", alias="OTEL_EXPORTER_OTLP_ENDPOINT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    rate_limit_requests_per_minute: int = Field(
        default=120,
        alias="RATE_LIMIT_REQUESTS_PER_MINUTE",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def parsed_monthly_budget(self) -> Decimal:
        raw = self.default_monthly_budget.strip()
        if not raw or raw == "replace-me":
            return Decimal("25.00")
        return Decimal(raw)

    @property
    def parsed_per_task_budget(self) -> Decimal:
        raw = self.default_per_task_budget.strip()
        if not raw or raw == "replace-me":
            return Decimal("1.00")
        return Decimal(raw)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()
