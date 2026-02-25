"""Application configuration for life_scheduler."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-backed settings."""

    graph_client_id: str = Field(alias="GRAPH_CLIENT_ID")
    graph_tenant_id: str = Field(default="common", alias="GRAPH_TENANT_ID")
    timezone: str = Field(default="America/Chicago", alias="TIMEZONE")
    execution_calendar_name: str = Field(default="Execution", alias="EXECUTION_CALENDAR_NAME")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    sqlite_path: str = Field(default="./life_scheduler.db", alias="SQLITE_PATH")

    auto_event_prefix: str = "[AUTO]"
    app_marker: str = "LIFE_SCHEDULER_MANAGED_V1"
    app_category: str = "LifeScheduler-Auto"
    default_day_start: str = "07:00"
    default_day_end: str = "22:00"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""

    return Settings()
