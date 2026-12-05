"""Alert creation from risk scores, lifecycle transitions, notes and history.

The caller owns the transaction. The database also enforces "one open alert per grid"
through a partial unique index, so a race can never produce duplicates.
"""
import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.rules import (
    ACKNOWLEDGED,
    ACTIVE,
    OPEN_STATUSES,
    can_transition,
    is_condition_eased,
    should_alert,
)
from app.core.errors import AppError
from app.models import Alert, AlertHistory, RiskScore
from app.risk_engine.config import Thresholds

log = logging.getLogger(__name__)

MAX_NOTE_LENGTH = 2000


async def evaluate_scores(session: AsyncSession, scores: list[RiskScore],
                          thresholds: Thresholds, now: datetime) -> list[Alert]:
    """Apply the alert rules to freshly stored scores. Returns the alerts created.

    - Grid has an open alert: never create another; only refresh its "condition eased" flag.
    - Otherwise create one if the category/rise rule fires (R5.2).
    """
    if not scores:
        return []
    grid_ids = [s.grid_id for s in scores]
    open_by_grid = {a.grid_id: a for a in (await session.execute(
        select(Alert).where(Alert.grid_id.in_(grid_ids), Alert.status.in_(OPEN_STATUSES))
    )).scalars()}
    last_score_by_grid = {a.grid_id: a.score for a in (await session.execute(
        select(Alert).ext(distinct_on(Alert.grid_id)).where(Alert.grid_id.in_(grid_ids))
        .order_by(Alert.grid_id, Alert.created_at.desc(), Alert.id.desc()))).scalars()}

    created: list[Alert] = []
    for score in scores:
        open_alert = open_by_grid.get(score.grid_id)
        if open_alert is not None:
            if score.category != "NO_DATA":  # no data says nothing about whether it eased
                open_alert.condition_eased = is_condition_eased(score.category, thresholds)
            continue
        last_score = last_score_by_grid.get(score.grid_id)
        corroborated = "LIVE_CORROBORATED" in (score.explanation or {}).get("flags", [])
        trigger = should_alert(score.score, score.category, thresholds, last_score,
                               low_confidence=bool(score.low_confidence),
                               live_corroborated=corroborated, confidence=score.confidence)
        if trigger is None:
            if score.low_confidence and should_alert(
                    score.score, score.category, thresholds, last_score) is not None:
                log.info("alert for grid %s held back: score %s is low confidence (%s)",
                         score.grid_id, score.score, score.confidence)
            continue
        alert = Alert(
            grid_id=score.grid_id, risk_score_id=score.id, score=score.score,
            severity=score.category, trigger_reason=trigger.reason,
            confidence=score.confidence, low_confidence=score.low_confidence,
            status=ACTIVE, is_synthetic=score.is_synthetic, created_at=now)
        try:
            async with session.begin_nested():
                session.add(alert)
                await session.flush()
                session.add(AlertHistory(alert_id=alert.id, from_status=None, to_status=ACTIVE,
                                         note=trigger.reason, at=now))
                await session.flush()
        except IntegrityError:  # another writer opened one first; keep theirs
            log.info("alert for grid %s already open (race), skipped", score.grid_id)
            continue
        created.append(alert)
    return created


async def _get_for_update(session: AsyncSession, alert_id: int) -> Alert:
    alert = (await session.execute(select(Alert).where(Alert.id == alert_id).with_for_update())
             ).scalar_one_or_none()
    if alert is None:
        raise AppError(404, "ALERT_NOT_FOUND", f"Alert {alert_id} does not exist")
    return alert


def _clean_note(note: str | None) -> str | None:
    note = (note or "").strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise AppError(422, "NOTE_TOO_LONG", f"Note must be at most {MAX_NOTE_LENGTH} characters")
    return note or None


async def transition(session: AsyncSession, alert_id: int, to_status: str, actor_id: int | None,
                     now: datetime, note: str | None = None) -> Alert:
    """ACTIVE -> ACKNOWLEDGED -> RESOLVED. Anything else is a 409 (R5.1)."""
    note = _clean_note(note)
    alert = await _get_for_update(session, alert_id)
    if not can_transition(alert.status, to_status):
        raise AppError(409, "INVALID_ALERT_TRANSITION",
                       f"Cannot move alert from {alert.status} to {to_status}",
                       {"from": alert.status, "to": to_status})
    session.add(AlertHistory(alert_id=alert.id, from_status=alert.status, to_status=to_status,
                             actor_id=actor_id, note=note, at=now))
    alert.status = to_status
    if to_status == ACKNOWLEDGED and actor_id is not None:
        alert.assigned_operator_id = actor_id
    await session.flush()
    return alert


async def add_note(session: AsyncSession, alert_id: int, actor_id: int | None, note: str,
                   now: datetime) -> AlertHistory:
    """Append an operator note (history row with from_status == to_status)."""
    text_ = _clean_note(note)
    if text_ is None:
        raise AppError(422, "NOTE_EMPTY", "Note must not be empty")
    alert = await _get_for_update(session, alert_id)
    entry = AlertHistory(alert_id=alert.id, from_status=alert.status, to_status=alert.status,
                         actor_id=actor_id, note=text_, at=now)
    session.add(entry)
    await session.flush()
    return entry


async def get_history(session: AsyncSession, alert_id: int) -> list[AlertHistory]:
    return list((await session.execute(
        select(AlertHistory).where(AlertHistory.alert_id == alert_id)
        .order_by(AlertHistory.at, AlertHistory.id))).scalars())
