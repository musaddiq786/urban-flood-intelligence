"""Data-source health, shared by the dashboard, /health/data-sources and the SSE feed."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DataSource

# Sources whose data is intentionally static never count as stale.
STATIC_CATEGORIES = ("ELEVATION", "HISTORICAL_FLOOD")


def source_status(src: DataSource, now: datetime) -> str:
    """ERROR (last attempt failed) > NO_DATA (never received) > STALE > OK."""
    if src.last_error_at and (src.last_success_at is None
                              or src.last_error_at > src.last_success_at):
        return "ERROR"
    if src.last_record_at is None:
        return "NO_DATA"
    if src.category not in STATIC_CATEGORIES \
            and (now - src.last_record_at).total_seconds() > src.max_age_seconds:
        return "STALE"
    return "OK"


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def source_out(src: DataSource, now: datetime) -> dict:
    age = None if src.last_record_at is None else max(
        0.0, (now - src.last_record_at).total_seconds())
    return {
        "id": src.id, "key": src.key, "name": src.name, "category": src.category,
        "kind": src.kind, "is_synthetic": src.is_synthetic, "enabled": src.enabled,
        "status": source_status(src, now), "freshness_seconds": age,
        "max_age_seconds": src.max_age_seconds, "error_count": src.error_count,
        "last_success_at": _iso(src.last_success_at), "last_record_at": _iso(src.last_record_at),
        "last_error_at": _iso(src.last_error_at), "last_error": src.last_error,
    }


async def list_sources(session: AsyncSession, now: datetime) -> list[dict]:
    rows = (await session.execute(select(DataSource).order_by(DataSource.key))).scalars()
    return [source_out(s, now) for s in rows]
