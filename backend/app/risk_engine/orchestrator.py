"""Glue between the database and the pure risk model.

  load active config -> load latest inputs per grid -> model.score() -> store RiskScore rows
"""
import logging
import time
from datetime import datetime, timedelta

import h3
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.geospatial.service import GridContext
from app.models import (
    CitizenComplaint,
    CityConfiguration,
    DrainageObservation,
    ElevationObservation,
    HistoricalFloodEvent,
    RainfallObservation,
    RiskModelConfiguration,
    RiskScore,
    RiskThreshold,
    WaterLevelObservation,
)
from app.risk_engine.config import RiskConfig, Thresholds
from app.risk_engine.inputs import (
    ComplaintInput,
    DrainageInput,
    GridInputs,
    HistoryEvent,
    RainInput,
    WaterInput,
)
from app.risk_engine.model import RiskModel, RiskResult, WeightedBaselineModel

log = logging.getLogger(__name__)


# ---------------- configuration storage ----------------
async def ensure_default_config(session: AsyncSession) -> None:
    """Create version 1 of the model config and thresholds if none exist."""
    if (await session.execute(select(RiskModelConfiguration.id).where(
            RiskModelConfiguration.is_active))).first() is None:
        cfg = RiskConfig()
        session.add(RiskModelConfiguration(
            version=1, weights=cfg.weights, factor_params=cfg.params.model_dump(),
            is_active=True, note="Default baseline configuration"))
    if (await session.execute(select(RiskThreshold.id).where(RiskThreshold.is_active))).first() \
            is None:
        session.add(RiskThreshold(is_active=True, **Thresholds().model_dump()))
    await session.flush()


async def load_active_config(session: AsyncSession
                             ) -> tuple[RiskConfig, Thresholds, int, int]:
    await ensure_default_config(session)
    row = (await session.execute(select(RiskModelConfiguration).where(
        RiskModelConfiguration.is_active))).scalar_one()
    th = (await session.execute(select(RiskThreshold).where(RiskThreshold.is_active))
          ).scalar_one()
    config = RiskConfig(version=row.version, weights=row.weights, params=row.factor_params)
    thresholds = Thresholds(
        low_max=th.low_max, moderate_max=th.moderate_max, high_max=th.high_max,
        alert_min_category=th.alert_min_category, alert_delta=th.alert_delta,
        low_confidence_threshold=th.low_confidence_threshold)
    return config, thresholds, row.id, th.id


# ---------------- input loading ----------------
async def _latest_per_grid(session: AsyncSession, model, grid_ids: list[int]) -> dict:
    stmt = (select(model).ext(distinct_on(model.grid_id))
            .where(model.grid_id.in_(grid_ids), model.validation_status != "REJECTED")
            .order_by(model.grid_id, model.observed_at.desc()))
    return {r.grid_id: r for r in (await session.execute(stmt)).scalars()}


async def load_inputs(session: AsyncSession, grid: GridContext, grid_ids: list[int],
                      now: datetime, config: RiskConfig) -> list[GridInputs]:
    all_ids = list(grid.id_to_h3)
    rain = await _latest_per_grid(session, RainfallObservation, grid_ids)
    drain = await _latest_per_grid(session, DrainageObservation, grid_ids)
    elev_all = await _latest_per_grid(session, ElevationObservation, all_ids)
    elev_range = None
    if elev_all:
        values = [e.elevation_m for e in elev_all.values()]
        elev_range = (min(values), max(values))

    # Latest water reading per station, then spread to nearby cells.
    water_rows = (await session.execute(
        select(WaterLevelObservation).ext(distinct_on(WaterLevelObservation.station_id))
        .order_by(WaterLevelObservation.station_id, WaterLevelObservation.observed_at.desc())
    )).scalars().all()
    rings = config.params.water_influence_rings

    def water_for(grid_id: int) -> WaterInput | None:
        h = grid.id_to_h3[grid_id]
        best, best_d = None, None
        for w in water_rows:
            d = h3.grid_distance(h, grid.id_to_h3[w.grid_id])
            if d <= rings and (best_d is None or d < best_d):
                best, best_d = w, d
        return None if best is None else WaterInput(best.level_m, best.danger_level_m,
                                                    best.observed_at)

    history: dict[int, list[HistoryEvent]] = {}
    for ev in (await session.execute(select(HistoricalFloodEvent).where(
            HistoricalFloodEvent.grid_id.in_(grid_ids)))).scalars():
        history.setdefault(ev.grid_id, []).append(
            HistoryEvent(ev.observed_at, ev.severity, ev.flooded))

    window_start = now - timedelta(hours=config.params.complaint_window_hours)
    complaints: dict[int, list[ComplaintInput]] = {}
    for c in (await session.execute(select(CitizenComplaint).where(
            CitizenComplaint.grid_id.in_(grid_ids),
            CitizenComplaint.observed_at >= window_start))).scalars():
        complaints.setdefault(c.grid_id, []).append(
            ComplaintInput(c.observed_at, c.verification_status))

    out = []
    has_history_data = bool(
        (await session.execute(select(HistoricalFloodEvent.id).limit(1))).first())
    has_complaint_data = bool(
        (await session.execute(select(CitizenComplaint.id).limit(1))).first())
    for gid in grid_ids:
        r, d, e = rain.get(gid), drain.get(gid), elev_all.get(gid)
        out.append(GridInputs(
            grid_id=gid,
            rainfall=r and RainInput(r.intensity_mm_per_hr, r.accumulated_mm, r.observed_at),
            water=water_for(gid),
            elevation_m=e.elevation_m if e else None, elevation_range_m=elev_range,
            drainage=d and DrainageInput(d.capacity_score, d.condition, d.blocked, d.observed_at),
            # "No events" is only meaningful if a history dataset was loaded at all.
            history=history.get(gid, []) if has_history_data else None,
            complaints=complaints.get(gid, []) if has_complaint_data else None,
        ))
    return out


# ---------------- recalculation ----------------
async def recalculate(session: AsyncSession, grid: GridContext, now: datetime,
                      grid_ids: list[int] | None = None,
                      model: RiskModel | None = None) -> list[tuple[RiskScore, RiskResult]]:
    """Score the given grids (default: all) and store one RiskScore row each."""
    model = model or WeightedBaselineModel()
    started = time.perf_counter()
    grid_ids = grid_ids or sorted(grid.id_to_h3)
    config, thresholds, config_id, threshold_id = await load_active_config(session)
    synthetic = (await session.execute(select(CityConfiguration.is_synthetic).where(
        CityConfiguration.id == grid.city_id))).scalar_one()

    stored = []
    for inp in await load_inputs(session, grid, grid_ids, now, config):
        res = model.score(inp, config, thresholds, now)
        row = RiskScore(
            grid_id=res.grid_id, score=res.score, category=res.category,
            confidence=res.confidence, low_confidence=res.low_confidence,
            calculated_at=now, model_name=res.model_name, model_version=res.model_version,
            config_id=config_id, threshold_id=threshold_id,
            factors=res.factors, explanation={**res.explanation, "flags": res.flags},
            inputs_snapshot=res.inputs_snapshot, is_synthetic=synthetic)
        session.add(row)
        stored.append((row, res))
    await session.flush()
    log.info("risk recalculated grids=%d ms=%.1f", len(stored),
             (time.perf_counter() - started) * 1000)
    return stored


class RecalcQueue:
    """Collects 'this grid changed' marks so a burst of ingestion causes ONE recalculation."""

    def __init__(self) -> None:
        self._dirty: set[int] = set()

    def mark(self, grid_ids: list[int] | set[int]) -> None:
        self._dirty.update(grid_ids)

    def drain(self) -> list[int]:
        ids, self._dirty = sorted(self._dirty), set()
        return ids

    def __len__(self) -> int:
        return len(self._dirty)

