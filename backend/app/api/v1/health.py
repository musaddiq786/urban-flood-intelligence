"""Liveness and readiness. /health and /health/ready are intentionally public."""
import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import envelope
from app.core.config import get_settings
from app.core.db import get_engine, get_session
from app.models import User
from app.runtime import get_runtime
from app.security.deps import viewer
from app.services.sources import list_sources

router = APIRouter(prefix="/health")


@router.get("")
async def liveness() -> dict:
    """Process is up. Does not touch dependencies."""
    return {"status": "ok"}


async def _check_db() -> str:
    try:
        async with get_engine().connect() as conn:
            await asyncio.wait_for(conn.execute(text("SELECT 1")), timeout=3)
        return "ok"
    except Exception as exc:  # report, never crash the health probe
        return f"error: {type(exc).__name__}"


async def _check_redis() -> str:
    """Redis is optional: nothing but this probe uses it. An empty REDIS_URL turns it off."""
    url = get_settings().redis_url
    if not url:
        return "disabled"
    client = Redis.from_url(url)
    try:
        await asyncio.wait_for(client.ping(), timeout=3)
        return "ok"
    except Exception as exc:
        return f"error: {type(exc).__name__}"
    finally:
        await client.aclose()


@router.get("/data-sources")
async def data_sources(_: User = Depends(viewer), session: AsyncSession = Depends(get_session)):
    """Freshness and error state of every data source (any logged-in role)."""
    return envelope(await list_sources(session, datetime.now(UTC)))


async def _check_spool() -> str:
    """The offline buffer file must be readable and writable, even when PostgreSQL is down."""
    try:
        await asyncio.wait_for(
            asyncio.to_thread(get_runtime().spool.health, datetime.now(UTC)), timeout=3)
        return "ok"
    except Exception as exc:
        return f"error: {type(exc).__name__}"


@router.get("/ready")
async def readiness(response: Response) -> dict:
    """Required dependencies reachable. Returns 503 if the database or the spool fails.

    Redis is reported but never makes the service "degraded": it is optional.
    """
    checks = {"database": await _check_db(), "redis": await _check_redis(),
              "spool": await _check_spool()}
    ok = checks["database"] == "ok" and checks["spool"] == "ok"
    if not ok:
        response.status_code = 503
    return {"status": "ready" if ok else "degraded", "checks": checks}
