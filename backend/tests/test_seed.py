"""Role seeding and the dev-admin seed command."""
import os
import subprocess
import sys

import pytest
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.models import Role, User
from app.security.passwords import verify_password
from app.security.users import ROLES, ensure_roles, seed_dev_admin

BACKEND = __file__.rsplit("tests", 1)[0]


def settings(**kw) -> Settings:
    return Settings(jwt_secret="x" * 40, **kw)


async def test_roles_are_created_once(sessions):
    async with sessions() as s:
        await ensure_roles(s)
        await ensure_roles(s)
        await s.commit()
        names = (await s.execute(select(Role.name))).scalars().all()
        assert sorted(names) == sorted(ROLES)


async def test_dev_admin_is_created_with_generated_password_and_is_idempotent(sessions):
    async with sessions() as s:
        user, created, password = await seed_dev_admin(s, settings(app_env="development"))
        await s.commit()
        assert password and len(password) >= 16
        assert [r.name for r in user.roles] == ["ADMIN"]
        assert verify_password(password, user.password_hash)
        again, created_again, second = await seed_dev_admin(s, settings(app_env="development"))
        assert created and not created_again and second is None and again.id == user.id
        assert (await s.execute(select(func.count()).select_from(User))).scalar_one() == 1


async def test_dev_admin_accepts_explicit_password(sessions):
    async with sessions() as s:
        user, _, generated = await seed_dev_admin(s, settings(), "me@example.com",
                                                  "my-own-password")
        assert generated is None and verify_password("my-own-password", user.password_hash)


@pytest.mark.parametrize("kw", [{"app_env": "production", "app_mode": "production"},
                                {"app_env": "development", "app_mode": "production"},
                                {"app_env": "production", "app_mode": "demo"}])
async def test_dev_admin_refuses_outside_demo(sessions, kw):
    async with sessions() as s:
        with pytest.raises(RuntimeError, match="Refusing"):
            await seed_dev_admin(s, settings(**kw))
        assert (await s.execute(select(func.count()).select_from(User))).scalar_one() == 0


def test_cli_refuses_in_production_with_nonzero_exit(sessions):
    """Runs the real command line in a subprocess against the test database."""
    env = {**os.environ, "APP_ENV": "production", "APP_MODE": "production",
           "DATABASE_URL": get_settings().database_url}
    done = subprocess.run([sys.executable, "-m", "app.cli", "seed-dev-admin"], cwd=BACKEND,
                          env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "Refusing" in done.stderr
