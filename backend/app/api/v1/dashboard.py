"""/dashboard: one call that feeds the overview page."""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.rules import OPEN_STATUSES
from app.api.common import envelope
from app.api.v1.risk import SCORE_CATEGORIES, latest_score_alias
from app.core.db import get_session
from app.models import Alert, User
from app.runtime import Runtime, get_runtime
from app.security.deps import viewer
from app.services.sources import list_sources

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
async def summary(_: User = Depends(viewer), session: AsyncSession = Depends(get_session),
                  rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    now = datetime.now(UTC)
    latest = latest_score_alias()
    counts = dict.fromkeys(SCORE_CATEGORIES, 0)
    for cat, n in (await session.execute(
            select(latest.category, func.count()).group_by(latest.category))).all():
        counts[cat] = n
    # Cells never scored yet count as NO_DATA so the total always equals the grid size.
    counts["NO_DATA"] += len(grid.id_to_h3) - sum(counts.values())
    stats = (await session.execute(select(
        func.avg(latest.confidence), func.max(latest.calculated_at),
        func.count().filter(latest.low_confidence.is_(True)),
        func.max(latest.score)))).one()
    alert_counts = dict((await session.execute(
        select(Alert.status, func.count()).where(Alert.status.in_(OPEN_STATUSES))
        .group_by(Alert.status))).all())
    eased = (await session.execute(select(func.count()).select_from(Alert).where(
        Alert.status.in_(OPEN_STATUSES), Alert.condition_eased.is_(True)))).scalar_one()
    sources = await list_sources(session, now)
    return envelope({
        "city": {"slug": rt.city.slug, "name": rt.city.name, "is_synthetic": rt.city.is_synthetic},
        "mode": "demo" if rt.settings.is_demo else "production",
        "total_grids": len(grid.id_to_h3),
        "risk_counts": counts,
        "max_score": stats[3],
        "average_confidence": None if stats[0] is None else round(stats[0], 1),
        "low_confidence_grids": stats[2],
        "last_calculated_at": stats[1].isoformat() if stats[1] else None,
        "open_alerts": {"ACTIVE": alert_counts.get("ACTIVE", 0),
                        "ACKNOWLEDGED": alert_counts.get("ACKNOWLEDGED", 0),
                        "condition_eased": eased},
        "sources": {"total": len(sources),
                    "unhealthy": sum(1 for s in sources if s["status"] in ("ERROR", "STALE"))},
        "offline_buffer": rt.spool.health(now),
    })
