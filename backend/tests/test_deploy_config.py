"""Deployment-related behaviour: database URL handling, API docs switch, optional Redis,
and the first-admin bootstrap. Tests that need PostgreSQL use the `sessions` fixture and are
skipped (visibly) when it is not running."""
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.api.v1 import health
from app.cli import bootstrap_credentials
from app.core.config import Settings, get_settings, normalize_database_url
from app.core.errors import AppError
from app.main import create_app
from app.models import User
from app.security.users import bootstrap_admin, create_user


# ------------------------------------------------------ DATABASE_URL
@pytest.mark.parametrize("given,expected", [
    ("postgres://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
    ("postgresql://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ("postgresql://u:p@h/db?sslmode=require", "postgresql+asyncpg://u:p@h/db?ssl=require"),
    ("postgres://u:p@h/db?sslmode=verify-full&application_name=x",
     "postgresql+asyncpg://u:p@h/db?ssl=verify-full&application_name=x"),
    ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ("postgresql+asyncpg://u:p@h/db?ssl=require", "postgresql+asyncpg://u:p@h/db?ssl=require"),
])
def test_database_url_is_made_asyncpg_compatible(given, expected):
    assert normalize_database_url(given) == expected


def test_unknown_sslmode_is_dropped_and_explicit_ssl_wins():
    assert normalize_database_url("postgres://u:p@h/db?sslmode=bogus") \
        == "postgresql+asyncpg://u:p@h/db"
    assert normalize_database_url("postgres://u:p@h/db?ssl=require&sslmode=disable") \
        == "postgresql+asyncpg://u:p@h/db?ssl=require"


def test_password_with_special_characters_is_kept_byte_for_byte():
    url = "postgres://user:p%40ss%2Fw%3Ard@dpg-x-a:5432/flood?sslmode=require"
    assert normalize_database_url(url) \
        == "postgresql+asyncpg://user:p%40ss%2Fw%3Ard@dpg-x-a:5432/flood?ssl=require"


def test_other_urls_are_left_alone():
    assert normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_settings_apply_the_normalisation(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@h:5432/db?sslmode=require")
    assert Settings().database_url == "postgresql+asyncpg://u:p@h:5432/db?ssl=require"


# ------------------------------------------------------ API docs switch
def test_docs_default_to_on_outside_production_and_off_in_production():
    assert Settings(app_env="development").docs_enabled is True
    assert Settings(app_env="production", app_mode="production").docs_enabled is False


def test_docs_can_be_forced_either_way():
    assert Settings(app_env="development", enable_api_docs=False).docs_enabled is False
    assert Settings(app_env="production", app_mode="production",
                    enable_api_docs=True).docs_enabled is True


async def _status(monkeypatch, paths, **env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    try:
        app = create_app()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return [(await c.get(p)).status_code for p in paths]
    finally:
        get_settings.cache_clear()


async def test_interactive_docs_are_served_in_development(monkeypatch):
    codes = await _status(monkeypatch, ["/docs", "/openapi.json"], APP_ENV="development")
    assert codes == [200, 200]


async def test_interactive_docs_are_gone_in_production(monkeypatch):
    codes = await _status(monkeypatch, ["/docs", "/redoc", "/openapi.json"],
                          APP_ENV="production", APP_MODE="production")
    assert codes == [404, 404, 404]


async def test_api_keeps_working_when_docs_are_off(monkeypatch):
    codes = await _status(monkeypatch, ["/api/v1/health"], ENABLE_API_DOCS="false")
    assert codes == [200]


# ------------------------------------------------------ Redis is optional
async def test_readiness_ignores_a_missing_redis(client, monkeypatch):
    async def ok():
        return "ok"

    async def redis_down():
        return "error: ConnectionError"
    monkeypatch.setattr(health, "_check_db", ok)
    monkeypatch.setattr(health, "_check_spool", ok)
    monkeypatch.setattr(health, "_check_redis", redis_down)
    r = await client.get("/api/v1/health/ready")
    assert r.status_code == 200
    assert r.json()["status"] == "ready" and r.json()["checks"]["redis"].startswith("error")


async def test_readiness_still_fails_when_the_database_is_down(client, monkeypatch):
    async def ok():
        return "ok"

    async def db_down():
        return "error: ConnectionRefusedError"
    monkeypatch.setattr(health, "_check_db", db_down)
    monkeypatch.setattr(health, "_check_spool", ok)
    monkeypatch.setattr(health, "_check_redis", ok)
    assert (await client.get("/api/v1/health/ready")).status_code == 503


async def test_empty_redis_url_means_disabled(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "")
    get_settings.cache_clear()
    try:
        assert await health._check_redis() == "disabled"
    finally:
        get_settings.cache_clear()


# ------------------------------------------------------ bootstrap credentials
def test_credentials_come_from_the_environment():
    env = {"BOOTSTRAP_ADMIN_EMAIL": "ops@example.com", "BOOTSTRAP_ADMIN_PASSWORD": "pw-123456789"}
    assert bootstrap_credentials(env) == ("ops@example.com", "pw-123456789")


def test_no_credentials_means_none_and_never_prompts_without_a_terminal():
    assert bootstrap_credentials({}) is None
    assert bootstrap_credentials({"BOOTSTRAP_ADMIN_EMAIL": "ops@example.com"}) is None
    assert bootstrap_credentials({"BOOTSTRAP_ADMIN_PASSWORD": "x" * 20}) is None


def test_email_can_be_given_as_an_argument_but_the_password_cannot():
    env = {"BOOTSTRAP_ADMIN_PASSWORD": "pw-123456789"}
    assert bootstrap_credentials(env, "ops@example.com") == ("ops@example.com", "pw-123456789")
    import inspect
    assert "password" not in inspect.signature(bootstrap_credentials).parameters


def test_password_is_prompted_only_when_a_terminal_is_attached(monkeypatch):
    monkeypatch.setattr("app.cli.getpass.getpass", lambda *_: "typed-password-1")
    env = {"BOOTSTRAP_ADMIN_EMAIL": "ops@example.com"}
    assert bootstrap_credentials(env, interactive=True) == ("ops@example.com", "typed-password-1")
    assert bootstrap_credentials(env, interactive=False) is None


# ----------------------------------------------------- bootstrap_admin (needs PostgreSQL)
async def _count_admins(session):
    return (await session.execute(select(func.count()).select_from(User))).scalar_one()


async def test_first_admin_is_created_with_the_admin_role(sessions):
    async with sessions() as s:
        user, created = await bootstrap_admin(s, "root@example.com", "a-long-enough-password")
        await s.commit()
    assert created and user is not None
    async with sessions() as s:
        row = (await s.execute(select(User).where(User.email == "root@example.com"))).scalar_one()
        assert [r.name for r in row.roles] == ["ADMIN"]
        assert row.password_hash and "a-long-enough-password" not in row.password_hash


async def test_second_run_changes_nothing(sessions):
    async with sessions() as s:
        await bootstrap_admin(s, "root@example.com", "a-long-enough-password")
        await s.commit()
    async with sessions() as s:
        user, created = await bootstrap_admin(s, "other@example.com", "another-long-password")
        await s.commit()
        assert (user, created) == (None, False)
        assert await _count_admins(s) == 1


async def test_bootstrap_is_skipped_when_any_admin_exists(sessions):
    async with sessions() as s:
        await create_user(s, "existing@example.com", "Existing", "a-long-enough-password",
                          "ADMIN")
        await s.commit()
    async with sessions() as s:
        assert await bootstrap_admin(s, "new@example.com", "another-long-password") \
            == (None, False)


async def test_a_viewer_does_not_block_the_first_admin(sessions):
    async with sessions() as s:
        await create_user(s, "viewer@example.com", "Viewer", "a-long-enough-password", "VIEWER")
        await s.commit()
    async with sessions() as s:
        user, created = await bootstrap_admin(s, "root@example.com", "a-long-enough-password")
        await s.commit()
    assert created and user.email == "root@example.com"


async def test_weak_password_is_rejected_and_nothing_is_stored(sessions):
    async with sessions() as s:
        with pytest.raises(AppError) as err:
            await bootstrap_admin(s, "root@example.com", "short")
        assert err.value.code == "WEAK_PASSWORD" and "short" not in err.value.message
        await s.rollback()
        assert await _count_admins(s) == 0
