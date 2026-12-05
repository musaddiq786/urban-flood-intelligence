"""Application settings, read from environment variables (and a .env file).

Every configurable value lives here so no other module reads os.environ.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_env: Literal["development", "production", "test"] = "development"
    app_mode: Literal["demo", "production"] = "demo"

    database_url: str = "postgresql+asyncpg://flood:flood@localhost:5433/flood"
    redis_url: str = "redis://localhost:6380/0"
    spool_path: str = "./spool/spool.sqlite3"

    jwt_secret: str = Field(default="", repr=False)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    cors_origins: str = "http://localhost:5173"
    allow_self_registration: bool = False
    rate_limit_per_minute: int = 120
    login_rate_limit_per_minute: int = 10

    city_config_path: str = "data/sample/mumbai_demo_city.json"

    # Ingestion / offline buffer tuning
    ingestion_interval_seconds: int = 60
    spool_poll_seconds: float = 2.0
    spool_backoff_base_seconds: float = 2.0
    spool_backoff_cap_seconds: float = 300.0
    spool_max_attempts: int = 8

    # Background work and request limits
    recalc_debounce_seconds: float = 5.0
    full_recalc_interval_seconds: float = 300.0
    background_tasks_enabled: bool = True
    max_ingest_payload_bytes: int = 65536
    max_csv_upload_bytes: int = 2_000_000

    # Realtime
    sse_heartbeat_seconds: int = 15
    sse_replay_buffer_size: int = 500

    @field_validator("jwt_secret")
    @classmethod
    def _secret_not_weak_in_production(cls, v: str) -> str:
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_demo(self) -> bool:
        return self.app_mode == "demo"

    def validate_for_runtime(self) -> None:
        """Fail fast on unsafe configuration. Called at application start."""
        if len(self.jwt_secret) < 32:
            raise RuntimeError("JWT_SECRET must be set and at least 32 characters long.")
        if self.app_env == "production" and self.app_mode == "demo":
            raise RuntimeError("APP_MODE=demo is not allowed when APP_ENV=production.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
