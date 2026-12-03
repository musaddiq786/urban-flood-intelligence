"""Liveness and readiness. /health and /health/ready are intentionally public."""
import asyncio

from fastapi import APIRouter, Response
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine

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
    client = Redis.from_url(get_settings().redis_url)
    try:
        await asyncio.wait_for(client.ping(), timeout=3)
        return "ok"
    except Exception as exc:
        return f"error: {type(exc).__name__}"
    finally:
        await client.aclose()


@router.get("/ready")
async def readiness(response: Response) -> dict:
    """Dependencies reachable. Returns 503 if any check fails."""
    checks = {"database": await _check_db(), "redis": await _check_redis()}
    ok = all(v == "ok" for v in checks.values())
    if not ok:
        response.status_code = 503
    return {"status": "ready" if ok else "degraded", "checks": checks}
