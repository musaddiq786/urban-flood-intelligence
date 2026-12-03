import asyncio
import os
from pathlib import Path

# Must be set before the app module reads settings.
os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 40)
os.environ["APP_ENV"] = "test"

import asyncpg  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402

# Point the whole test run at a separate database so dev data is never touched.
_dev_url = get_settings().database_url
TEST_DB = "flood_test"
TEST_URL = _dev_url.rsplit("/", 1)[0] + "/" + TEST_DB
os.environ["DATABASE_URL"] = TEST_URL
get_settings.cache_clear()

from app.geospatial.city import load_city_config  # noqa: E402
from app.geospatial.service import load_grid_context, sync_city_grid  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

CITY_PATH = Path(__file__).resolve().parents[2] / "data" / "sample" / "mumbai_demo_city.json"


async def _prepare_database() -> str | None:
    """Create flood_test + schema. Returns an error string if Postgres is unreachable."""
    admin_dsn = _dev_url.replace("+asyncpg", "").rsplit("/", 1)[0] + "/postgres"
    try:
        conn = await asyncpg.connect(admin_dsn, timeout=5)
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    try:
        if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname=$1", TEST_DB):
            await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as c:
        await c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        await c.run_sync(Base.metadata.create_all)  # tests only; production uses Alembic
    await engine.dispose()
    return None


@pytest.fixture(scope="session")
def db_error() -> str | None:
    return asyncio.run(_prepare_database())


@pytest.fixture
async def sessions(db_error):
    """Clean database for every test. Skipped (visibly) when PostGIS is not running."""
    if db_error:
        pytest.skip(f"PostGIS not reachable ({db_error}). Run: docker compose up -d db")
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with engine.begin() as c:
        await c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def city_cfg():
    return load_city_config(CITY_PATH)


@pytest.fixture
async def grid(sessions, city_cfg):
    async with sessions() as s:
        await sync_city_grid(s, city_cfg)
        await s.commit()
        return await load_grid_context(s, city_cfg)


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
