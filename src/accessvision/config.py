"""Runtime configuration.

Every stage reads settings from here; nothing reads os.environ directly.
Values come from (highest precedence first): explicit init kwargs, real
environment variables, then `.env`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

from accessvision.core.paths import project_root

DEFAULT_DATABASE_URL = "postgresql://accessvision:accessvision@localhost:5433/accessvision"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # absolute so the CLI works from any working directory
        env_file=str(project_root() / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = DEFAULT_DATABASE_URL

    # AI. Required from C08 onwards; free tier is the intended target.
    gemini_api_key: str = ""
    # Model ids move quickly - re-verify these against the live catalogue at C08.
    ai_classify_model: str = "gemini-3.5-flash"
    ai_judge_model: str = "gemini-3.5-flash"
    ai_escalate_model: str = ""  # empty -> no model escalation, same-model refine only
    ai_max_concurrency: int = Field(default=2, ge=1)
    ai_max_cost_usd: float = Field(default=1.50, ge=0.0)
    ai_mode: Literal["on", "degraded", "offline"] = "on"
    ai_provider: Literal["gemini", "fake"] = "gemini"

    # Observability. Optional, sampled, never required for CI.
    langsmith_api_key: str = ""
    langsmith_tracing: bool = False
    langsmith_project: str = "accessvision"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_gemini_key(self) -> bool:
        return bool(self.gemini_api_key.strip())

    @computed_field  # type: ignore[prop-decorator]
    @property
    def async_database_url(self) -> str:
        """SQLAlchemy URL for the async scanner driver (asyncpg)."""
        if self.database_url.startswith("postgresql+asyncpg://"):
            return self.database_url
        if self.database_url.startswith("postgresql://"):
            return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return self.database_url

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sync_database_url(self) -> str:
        """SQLAlchemy URL for the sync web/Alembic driver (psycopg)."""
        if self.database_url.startswith("postgresql+asyncpg://"):
            return self.database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
        if self.database_url.startswith("postgresql://"):
            return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)
        return self.database_url


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Drop the cached settings. Used by tests."""
    global _settings
    _settings = None
