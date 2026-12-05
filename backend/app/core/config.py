"""Application settings, read from environment variables (and a .env file).

Every configurable value lives here so no other module reads os.environ.
"""
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


def normalize_database_url(url: str) -> str:
    """Turn a platform-style PostgreSQL URL into one the asyncpg driver accepts.

    Hosting platforms (Render, Heroku, ...) hand out `postgres://` or `postgresql://` URLs and
    libpq-style `?sslmode=require`. SQLAlchemy would pick a sync driver for those, and asyncpg
    does not understand `sslmode`. So: use the asyncpg driver, and rename `sslmode` to `ssl`.
    URLs that already name a driver, and non-PostgreSQL URLs, are returned unchanged.
    """
    parts = urlsplit(url.strip())
    if parts.scheme not in ("postgres", "postgresql"):
        return url.strip()
    query = parse_qsl(parts.query, keep_blank_values=True)
    out: list[tuple[str, str]] = []
    has_ssl = any(k == "ssl" for k, _ in query)
    for key, value in query:
        if key == "sslmode":
            if value in _SSL_MODES and not has_ssl:
                out.append(("ssl", value))
            continue
        out.append((key, value))
    return urlunsplit(parts._replace(scheme="postgresql+asyncpg", query=urlencode(out)))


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
    # Interactive API docs (/docs, /redoc, /openapi.json). Unset = on, except in production.
    enable_api_docs: bool | None = None
    allow_self_registration: bool = False
    rate_limit_per_minute: int = 120
    login_rate_limit_per_minute: int = 10
    # How many proxies in front of the API append to X-Forwarded-For. 0 = ignore the header here
    # and use the connection address (which uvicorn may already have rewritten, see
    # FORWARDED_ALLOW_IPS). N > 0 = the client is the N-th address from the right, the one the
    # outermost trusted proxy appended; anything further left is client-controlled.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=5)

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

    @field_validator("database_url")
    @classmethod
    def _asyncpg_url(cls, v: str) -> str:
        return normalize_database_url(v)

    @property
    def docs_enabled(self) -> bool:
        if self.enable_api_docs is not None:
            return self.enable_api_docs
        return self.app_env != "production"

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
