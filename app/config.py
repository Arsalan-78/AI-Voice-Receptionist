"""
Application configuration using pydantic-settings.
All secrets and API keys are loaded from environment variables.
"""
import urllib.parse
from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _mask_database_url(url: str) -> str:
    """Return a safe-for-logs copy of the DB URL (password is removed)."""
    try:
        parsed = urllib.parse.urlparse(url)
        netloc = parsed.hostname or ""
        if parsed.port:
            netloc += f":{parsed.port}"
        if parsed.username:
            prefix = f"{parsed.username}:***@"
        else:
            prefix = ""
        return f"{parsed.scheme}://{prefix}{netloc}{parsed.path}"
    except Exception:
        return "***<could-not-parse-database-url>***"


def _append_sslmode_if_needed(url: str, environment: str) -> str:
    """
    In production mode, ensure SSL is enabled for the connection
    (Render / Neon / Supabase / all hosted Postgres providers require TLS).

    For asyncpg, we use the standard URL query parameter that asyncpg understands:
    ?ssl=true (or ?ssl=require for stricter validation).

    Does nothing if ssl is already present on the query string (respects
    the user's explicit choice), or if environment != production.
    """
    if environment != "production":
        return url
    try:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        # Check for both sslmode (psycopg2 style) and ssl (asyncpg style)
        if "sslmode" in qs or "ssl" in qs:
            return url
        new_query_items = list(urllib.parse.parse_qsl(parsed.query))
        new_query_items.append(("ssl", "require"))
        new_qs = urllib.parse.urlencode(new_query_items)
        return parsed._replace(query=new_qs).geturl()
    except Exception:
        return url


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
        description="Async-compatible PostgreSQL connection string (postgresql+asyncpg://).",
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
        description="Vapi Private API Key for accessing call logs and provisioning assistants",
    )
    vapi_public_key: str = Field(
        default="",
        description="Optional Vapi Public Key for browser Web SDK voice testing",
    )
    vapi_assistant_id: str = Field(
        default="",
        description="Optional Vapi Assistant ID for syncing and browser Web SDK calls",
    )
    public_base_url: str = Field(
        default="",
        description="Public HTTPS base URL where Vapi sends webhook events",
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
    def normalise_database_url(cls, v: str, info) -> str:
        """
        Three passes over the raw DB URL:
        1. Ensure the SQLAlchemy asyncpg driver scheme
           (postgresql:// | postgres://  →  postgresql+asyncpg://).
        2. In PRODUCTION automatically append ?sslmode=require unless the
           user has already set sslmode explicitly (hosted Postgres needs TLS).

        NOTE: environment is evaluated FIRST by pydantic from the env vars
        before this validator runs on database_url. To access environment
        we pull it directly from os.environ as a safe fallback too.
        """
        import os
        env_val = os.environ.get("ENVIRONMENT", "development").lower()
        if v.startswith("postgresql://"):
            v = v.replace("postgresql://", "postgresql+asyncpg://", 1)
        elif v.startswith("postgres://"):
            v = v.replace("postgres://", "postgresql+asyncpg://", 1)
        v = _append_sslmode_if_needed(v, env_val)
        return v

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_development(self) -> bool:
        return self.environment == "development"

    @property
    def masked_database_url(self) -> str:
        return _mask_database_url(self.database_url)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings singleton."""
    return Settings()
