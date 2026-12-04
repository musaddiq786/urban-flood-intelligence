"""Risk queries and the recalculate -> alert -> realtime-event pipeline."""
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.service import evaluate_scores
from app.geospatial.service import GridContext
from app.models import Alert, RiskScore
from app.realtime.bus import EventBus
from app.risk_engine.orchestrator import load_active_config, recalculate

MAX_CATEGORY_EVENTS = 200


async def latest_scores(session: AsyncSession, grid_ids: list[int] | None = None
                        ) -> dict[int, RiskScore]:
    """Most recent RiskScore per grid."""
    stmt = (select(RiskScore).ext(distinct_on(RiskScore.grid_id))
            .order_by(RiskScore.grid_id, RiskScore.calculated_at.desc(), RiskScore.id.desc()))
    if grid_ids is not None:
        stmt = stmt.where(RiskScore.grid_id.in_(grid_ids))
    return {r.grid_id: r for r in (await session.execute(stmt)).scalars()}


@dataclass
class RecalcOutcome:
    calculated_at: datetime
    scores: list[RiskScore]
    alerts: list[Alert]
    changes: list[dict] = field(default_factory=list)  # category moves vs previous score


async def recalculate_and_alert(session: AsyncSession, grid: GridContext, now: datetime,
                                grid_ids: list[int] | None = None
                                ) -> tuple[list[RiskScore], list[Alert]]:
    stored = await recalculate(session, grid, now, grid_ids)
    _, thresholds, _, _ = await load_active_config(session)
    scores = [row for row, _ in stored]
    return scores, await evaluate_scores(session, scores, thresholds, now)


async def run_recalculation(session: AsyncSession, grid: GridContext, now: datetime,
                            grid_ids: list[int] | None = None) -> RecalcOutcome:
    """Recalculate, raise alerts, and note which grids changed category. Caller commits."""
    previous = await latest_scores(session, grid_ids)
    scores, alerts = await recalculate_and_alert(session, grid, now, grid_ids)
    changes = []
    for s in scores:
        before = previous.get(s.grid_id)
        if before is not None and before.category != s.category:
            changes.append({"h3_index": grid.id_to_h3[s.grid_id], "from": before.category,
                            "to": s.category, "score": s.score})
    return RecalcOutcome(now, scores, alerts, changes)


def publish_outcome(bus: EventBus, grid: GridContext, outcome: RecalcOutcome) -> None:
    """Call AFTER the transaction committed, so clients never see data that was rolled back."""
    counts: dict[str, int] = {}
    for s in outcome.scores:
        counts[s.category] = counts.get(s.category, 0) + 1
    bus.publish("risk_update", {"calculated_at": outcome.calculated_at.isoformat(),
                                "grids": len(outcome.scores), "counts": counts,
                                "category_changes": len(outcome.changes)})
    for change in outcome.changes[:MAX_CATEGORY_EVENTS]:
        bus.publish("category_change", change)
    for a in outcome.alerts:
        bus.publish("alert", {"action": "created", "alert_id": a.id,
                              "h3_index": grid.id_to_h3[a.grid_id], "severity": a.severity,
                              "score": a.score, "low_confidence": a.low_confidence})
