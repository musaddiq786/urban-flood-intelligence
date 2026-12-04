"""/alerts: list, detail with history, acknowledge/resolve and notes."""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.rules import ACKNOWLEDGED, ACTIVE, RESOLVED
from app.alerts.service import add_note, get_history, transition
from app.api.common import PageParams, envelope, page_params, paginate
from app.core.db import get_session
from app.core.errors import AppError
from app.models import Alert, AlertHistory, User
from app.risk_engine.config import CATEGORIES
from app.runtime import Runtime, get_runtime
from app.security.deps import operator, viewer
from app.services.audit import audit

router = APIRouter(prefix="/alerts", tags=["alerts"])
STATUSES = (ACTIVE, ACKNOWLEDGED, RESOLVED)


class AlertPatch(BaseModel):
    status: str | None = Field(None, description="ACKNOWLEDGED or RESOLVED")
    note: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def _something_to_do(self):
        if self.status is None and not (self.note or "").strip():
            raise ValueError("provide a status change, a note, or both")
        return self


def alert_out(a: Alert, h3_index: str) -> dict:
    return {"id": a.id, "h3_index": h3_index, "grid_id": a.grid_id, "score": a.score,
            "severity": a.severity, "trigger_reason": a.trigger_reason,
            "confidence": a.confidence, "low_confidence": a.low_confidence,
            "status": a.status, "assigned_operator_id": a.assigned_operator_id,
            "condition_eased": a.condition_eased, "is_synthetic": a.is_synthetic,
            "risk_score_id": a.risk_score_id,
            "created_at": a.created_at.isoformat()}


def history_out(h: AlertHistory) -> dict:
    return {"id": h.id, "from_status": h.from_status, "to_status": h.to_status,
            "actor_id": h.actor_id, "note": h.note, "at": h.at.isoformat()}


@router.get("")
async def list_alerts(status: str | None = None, severity: str | None = None,
                      h3_index: str | None = None, low_confidence: bool | None = None,
                      condition_eased: bool | None = None, open_only: bool = False,
                      params: PageParams = Depends(page_params), _: User = Depends(viewer),
                      session: AsyncSession = Depends(get_session),
                      rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    stmt = select(Alert)
    if open_only:
        stmt = stmt.where(Alert.status.in_((ACTIVE, ACKNOWLEDGED)))
    if status:
        if status.upper() not in STATUSES:
            raise AppError(422, "INVALID_STATUS", f"Status must be one of {list(STATUSES)}")
        stmt = stmt.where(Alert.status == status.upper())
    if severity:
        if severity.upper() not in CATEGORIES:
            raise AppError(422, "INVALID_SEVERITY", f"Severity must be one of {CATEGORIES}")
        stmt = stmt.where(Alert.severity == severity.upper())
    if h3_index:
        stmt = stmt.where(Alert.grid_id == grid.h3_to_id.get(h3_index, -1))
    if low_confidence is not None:
        stmt = stmt.where(Alert.low_confidence == low_confidence)
    if condition_eased is not None:
        stmt = stmt.where(Alert.condition_eased == condition_eased)
    rows, meta = await paginate(
        session, stmt, params,
        {"created_at": Alert.created_at, "score": Alert.score, "severity": Alert.severity,
         "status": Alert.status, "confidence": Alert.confidence},
        [Alert.created_at.desc(), Alert.id.desc()])
    return envelope([alert_out(r[0], grid.id_to_h3[r[0].grid_id]) for r in rows], meta)


@router.get("/{alert_id}")
async def get_alert(alert_id: int, _: User = Depends(viewer),
                    session: AsyncSession = Depends(get_session),
                    rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    alert = (await session.execute(select(Alert).where(Alert.id == alert_id))).scalar_one_or_none()
    if alert is None:
        raise AppError(404, "ALERT_NOT_FOUND", f"Alert {alert_id} does not exist")
    history = await get_history(session, alert.id)
    return envelope({**alert_out(alert, grid.id_to_h3[alert.grid_id]),
                     "history": [history_out(h) for h in history]})


@router.patch("/{alert_id}")
async def patch_alert(alert_id: int, body: AlertPatch, request: Request,
                      user: User = Depends(operator),
                      session: AsyncSession = Depends(get_session),
                      rt: Runtime = Depends(get_runtime)):
    """Acknowledge/resolve (ACTIVE -> ACKNOWLEDGED -> RESOLVED) and/or add a note."""
    grid = await rt.get_grid()
    now = datetime.now(UTC)
    if body.status is not None:
        target = body.status.upper()
        if target not in (ACKNOWLEDGED, RESOLVED):
            raise AppError(422, "INVALID_STATUS", "Status can only be set to ACKNOWLEDGED or "
                           "RESOLVED")
        alert = await transition(session, alert_id, target, user.id, now, body.note)
        action = "alert.acknowledge" if target == ACKNOWLEDGED else "alert.resolve"
    else:
        entry = await add_note(session, alert_id, user.id, body.note or "", now)
        alert = (await session.execute(select(Alert).where(Alert.id == entry.alert_id))
                 ).scalar_one()
        action = "alert.note"
    audit(session, request, action, actor=user, entity="alert", entity_id=alert_id,
          detail={"status": alert.status, "has_note": bool((body.note or "").strip())})
    await session.commit()
    h3_index = grid.id_to_h3[alert.grid_id]
    rt.bus.publish("alert", {"action": "updated", "alert_id": alert.id, "h3_index": h3_index,
                             "status": alert.status, "severity": alert.severity})
    history = await get_history(session, alert.id)
    return envelope({**alert_out(alert, h3_index), "history": [history_out(h) for h in history]})
