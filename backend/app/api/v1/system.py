"""/system: version/mode info, operational metrics and the audit log."""
import asyncio
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, envelope, page_params, paginate
from app.core.db import get_session
from app.models import AuditLog, IngestionEvent, User
from app.runtime import Runtime, get_runtime
from app.security.deps import admin, viewer
from app.services.sources import list_sources

router = APIRouter(prefix="/system", tags=["system"])
API_VERSION = "0.1.0"


@router.get("/info")
async def info(_: User = Depends(viewer), rt: Runtime = Depends(get_runtime)):
    s = rt.settings
    return envelope({
        "version": API_VERSION, "environment": s.app_env,
        "mode": "demo" if s.is_demo else "production",
        "city": {"slug": rt.city.slug, "name": rt.city.name,
                 "is_synthetic": rt.city.is_synthetic},
        "uptime_seconds": round(time.monotonic() - rt.started_at, 1),
        "sse": {"heartbeat_seconds": s.sse_heartbeat_seconds,
                "subscribers": rt.bus.subscriber_count},
        "background_tasks": s.background_tasks_enabled,
        "self_registration": s.allow_self_registration and s.app_env != "production",
    })


@router.get("/metrics")
async def metrics(_: User = Depends(admin), session: AsyncSession = Depends(get_session),
                  rt: Runtime = Depends(get_runtime)):
    """Operational numbers: ingestion counts, risk calculation time, queue depth, data freshness."""
    now = datetime.now(UTC)
    rows = (await session.execute(select(
        IngestionEvent.category, IngestionEvent.status, func.count()
    ).group_by(IngestionEvent.category, IngestionEvent.status))).all()
    by_status: dict[str, int] = {}
    by_category: dict[str, dict[str, int]] = {}
    for category, status, n in rows:
        by_status[status] = by_status.get(status, 0) + n
        by_category.setdefault(category, {})[status] = n
    m = rt.recalc_metrics
    spool = await asyncio.to_thread(rt.spool.health, now)
    return envelope({
        "ingestion": {"by_status": by_status, "by_category": by_category},
        "risk_calculation": {
            "runs": m["count"], "last_ms": m["last_ms"], "max_ms": m["max_ms"],
            "average_ms": round(m["total_ms"] / m["count"], 1) if m["count"] else None,
            "last_at": m["last_at"]},
        "queues": {"spool_backlog": spool["backlog"], "spool_counts": spool["counts"],
                   "oldest_pending_age_seconds": spool["oldest_pending_age_seconds"],
                   "recalculation_pending_cells": len(rt.queue),
                   "sse_subscribers": rt.bus.subscriber_count},
        "data_freshness": [
            {"key": s["key"], "status": s["status"], "freshness_seconds": s["freshness_seconds"],
             "max_age_seconds": s["max_age_seconds"]} for s in await list_sources(session, now)],
        "since_start_seconds": round(time.monotonic() - rt.started_at, 1),
    })


@router.get("/audit-logs")
async def audit_logs(action: str | None = None, actor_email: str | None = None,
                     params: PageParams = Depends(page_params), _: User = Depends(admin),
                     session: AsyncSession = Depends(get_session)):
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if actor_email:
        stmt = stmt.where(AuditLog.actor_email == actor_email.lower())
    rows, meta = await paginate(
        session, stmt, params, {"at": AuditLog.at, "action": AuditLog.action},
        [AuditLog.at.desc(), AuditLog.id.desc()])
    return envelope([{"id": a.id, "at": a.at.isoformat(), "action": a.action,
                      "actor_id": a.actor_id, "actor_email": a.actor_email,
                      "entity": a.entity, "entity_id": a.entity_id, "detail": a.detail,
                      "ip": a.ip, "request_id": a.request_id} for a in (r[0] for r in rows)],
                    meta)
