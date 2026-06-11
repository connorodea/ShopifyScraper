"""Centralized settings loaded from environment variables / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://appscope:appscope@localhost:5432/appscope",
        alias="DATABASE_URL",
    )
    database_url_sync: str = Field(
        default="postgresql+psycopg://appscope:appscope@localhost:5432/appscope",
        alias="DATABASE_URL_SYNC",
    )

    # Redis / Celery
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    celery_broker_url: str = Field(default="redis://localhost:6379/0", alias="CELERY_BROKER_URL")
    celery_result_backend: str = Field(
        default="redis://localhost:6379/1", alias="CELERY_RESULT_BACKEND"
    )

    # Anthropic
    anthropic_api_key: str | None = Field(default=None, alias="ANTHROPIC_API_KEY")

    # Scraper
    scraper_user_agent: str = Field(
        default="AppScopeBot/0.1 (+contact: connor@upscaledinc.com)",
        alias="SCRAPER_USER_AGENT",
    )
    scraper_min_delay_seconds: float = Field(default=2.0, alias="SCRAPER_MIN_DELAY_SECONDS")
    scraper_max_delay_seconds: float = Field(default=4.0, alias="SCRAPER_MAX_DELAY_SECONDS")
    scraper_max_concurrency: int = Field(default=2, alias="SCRAPER_MAX_CONCURRENCY")
    scraper_raw_html_dir: Path = Field(default=REPO_ROOT / "data" / "raw", alias="SCRAPER_RAW_HTML_DIR")

    # Logging
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
