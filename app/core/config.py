"""Application settings validated at startup via pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_K8S_SECRETS_DIR = Path("/run/secrets/bankops")


class Settings(BaseSettings):
    """Typed runtime configuration. No production secrets may be hardcoded."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        secrets_dir=str(_K8S_SECRETS_DIR) if _K8S_SECRETS_DIR.is_dir() else None,
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "BankOps AI Simulator"
    app_env: Literal["local", "test", "ci", "staging", "demo"] = "local"
    simulator_disclaimer: str = (
        "EDUCATIONAL SIMULATOR ONLY — No real money, no real banking operations."
    )

    database_url: str = Field(
        default="postgresql+psycopg://bankops:bankops_dev_password@localhost:5432/bankops",
        description="PostgreSQL SQLAlchemy async URL using psycopg v3.",
    )
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        description="Redis URL (non-authoritative cache / rate limiting only).",
    )

    jwt_secret_key: SecretStr = Field(
        default=SecretStr("dev-only-change-me-minimum-32-characters-long"),
        min_length=32,
        description="HMAC secret key for JWT signing (override in CI/staging).",
    )
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=30, ge=1, le=1440)

    idempotency_ttl_hours: int = Field(default=24, ge=1, le=720)
    db_lock_timeout_ms: int = Field(default=3000, ge=100, le=30000)
    db_statement_timeout_ms: int = Field(default=5000, ge=500, le=60000)
    db_max_retries: int = Field(default=3, ge=1, le=10)

    otel_service_name: str = "bankops-ai-api"
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None,
        description="Optional OTLP/HTTP endpoint (e.g. local Grafana Alloy). Disabled when unset.",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
