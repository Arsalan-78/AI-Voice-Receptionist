"""
Application configuration using pydantic-settings.
All secrets and API keys are loaded from environment variables.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Environment ──────────────────────────────────────────────────────────
    environment: Literal["development", "production", "testing"] = "development"
    log_level: str = "INFO"

    # ── App ──────────────────────────────────────────────────────────────────
    app_name: str = "AI Voice Receptionist"
    app_version: str = "1.0.0"
    debug: bool = False

    # ── Database ─────────────────────────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://receptionist:receptionist@localhost:5432/receptionist_db",
        description="Async-compatible PostgreSQL connection string",
    )

    # ── Groq / LLM ───────────────────────────────────────────────────────────
    groq_api_key: str = Field(default="", description="Groq API key")
    groq_model: str = "llama-3.3-70b-versatile"
    groq_timeout_seconds: float = 10.0
    groq_max_tokens: int = 512
    groq_temperature: float = 0.2

    # ── Vapi ─────────────────────────────────────────────────────────────────
    vapi_webhook_secret: str = Field(
        default="",
        description="Optional shared secret for verifying Vapi webhook requests",
    )
    vapi_private_api_key: str = Field(
        default="",
        description="Vapi Private API Key for accessing call logs securely",
    )

    # ── Rate limiting ─────────────────────────────────────────────────────────
    rate_limit_per_minute: int = 60  # requests per IP per minute on /vapi/webhook

    # ── Business config ───────────────────────────────────────────────────────
    business_name: str = "Luxe Salon & Spa"
    business_phone: str = "+1-555-000-0000"
    available_services: list[str] = [
        "haircut",
        "facial",
        "manicure",
        "pedicure",
        "massage",
        "hair-color",
    ]
    business_timezone: str = "UTC"
    business_hours: dict[int, dict[str, str]] = {
        0: {"open": "10:00", "close": "19:00"},
        1: {"open": "10:00", "close": "19:00"},
        2: {"open": "10:00", "close": "19:00"},
        3: {"open": "10:00", "close": "19:00"},
        4: {"open": "10:00", "close": "19:00"},
        5: {"open": "10:00", "close": "19:00"},
        6: {},
    }
    appointment_slot_minutes: int = 30

    @field_validator("database_url", mode="before")
    @classmethod
    def ensure_asyncpg_driver(cls, v: str) -> str:
        """Ensure the connection string uses the asyncpg driver."""
        if v.startswith("postgresql://"):
            return v.replace("postgresql://", "postgresql+asyncpg://", 1)
        if v.startswith("postgres://"):
            return v.replace("postgres://", "postgresql+asyncpg://", 1)
        return v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_development(self) -> bool:
        return self.environment == "development"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings singleton."""
    return Settings()
