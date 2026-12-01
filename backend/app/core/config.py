from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "NEHA – AI-Powered Voice-Based Doctor Appointment System"
    app_env: str = "development"
    debug: bool = False
    port: int = 8000
    api_v1_prefix: str = "/api/v1"
    default_timezone: str = "Asia/Kolkata"
    demo_mode_banner: bool = True

    # Database
    database_url: str = "sqlite:///./neha_dev.db"

    # Security & JWT
    jwt_secret_key: str = "dev-only-insecure-secret-change-me-at-least-32-bytes"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    rate_limit_enabled: bool = True

    # CORS
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # Vapi Voice Integration
    vapi_server_secret: str = ""
    vapi_public_key: str = ""
    vapi_assistant_id: str = ""
    vapi_retention_disabled: bool = True
    voice_session_ttl_minutes: int = 30

    # Optional SMTP Email Delivery (disabled when smtp_host is empty)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@neha-health.example"
    smtp_use_tls: bool = True

    # Seed defaults (non-production demo only)
    seed_admin_email: str = "admin@neha-demo.health"
    seed_admin_password: str = "NehaAdmin!2026"
    seed_demo_user_password: str = "NehaDemo!2026"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        return [origin.strip().rstrip("/") for origin in value if origin.strip()]

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        url = (value or "").strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url:
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host.strip())

    def validate_production_safety(self) -> None:
        """Guard against unsafe defaults in production deployments."""
        if not self.is_production:
            return
        if self.is_sqlite:
            raise RuntimeError(
                "SQLite cannot be used as the database in production. "
                "Set DATABASE_URL to a PostgreSQL (e.g. Neon) connection string."
            )
        if "change-me" in self.jwt_secret_key or len(self.jwt_secret_key) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be set to a strong secret (>= 32 chars) in production."
            )
        if not self.vapi_server_secret:
            raise RuntimeError("VAPI_SERVER_SECRET must be configured in production.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
