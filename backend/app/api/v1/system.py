"""/system: version/mode info and the audit log."""
import time

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, envelope, page_params, paginate
from app.core.db import get_session
from app.models import AuditLog, User
from app.runtime import Runtime, get_runtime
from app.security.deps import admin, viewer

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
