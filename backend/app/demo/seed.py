"""Load the synthetic demo scenario through the normal ingestion service, then score it."""
import logging
from collections import Counter
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.demo.scenario import SOURCE_NAMES, build_scenario
from app.geospatial.city import CityConfig
from app.geospatial.service import GridContext
from app.ingestion.service import ingest
from app.models import DataSource
from app.services.risk_pipeline import RecalcOutcome, run_recalculation

log = logging.getLogger(__name__)


class DemoModeRequired(RuntimeError):
    """Demo data and the simulator exist only when APP_MODE=demo and APP_ENV is not production."""


def require_demo(settings: Settings) -> None:
    if settings.app_env == "production" or not settings.is_demo:
        raise DemoModeRequired("Demo data is only available with APP_MODE=demo "
                               "and APP_ENV not production.")


def station_cell(grid: GridContext, city: CityConfig) -> tuple[str, dict]:
    """The H3 cell holding the first water station, and its details as a dict."""
    if not city.water_stations:
        raise ValueError("The city configuration has no water station to build a scenario around")
    st = city.water_stations[0]
    return grid.mapper.point_to_cell(st.lat, st.lon), st.model_dump()


async def name_sources(session: AsyncSession) -> None:
    """Give demo sources readable names. Real sources are never touched."""
    rows = (await session.execute(select(DataSource).where(
        DataSource.key.in_(list(SOURCE_NAMES))))).scalars()
    for src in rows:
        src.name = SOURCE_NAMES[src.key]


async def seed_demo(session: AsyncSession, grid: GridContext, city: CityConfig,
                    settings: Settings, now: datetime, seed: int = 42,
                    recalculate: bool = True) -> tuple[dict, RecalcOutcome | None]:
    """Ingest the scenario and (optionally) score every cell. The caller commits.
    Returns (summary, recalculation outcome) so the caller can publish live events.

    Safe to run again: records with identical content (same `now` and seed) are reported as
    duplicates and ignored. With a new `now` it adds a fresh set of readings.
    """
    require_demo(settings)
    cell, station = station_cell(grid, city)
    records = build_scenario(list(grid.h3_to_id), cell, station, now, seed)

    outcome: Counter[tuple[str, str]] = Counter()
    for category, payload in records:
        result = await ingest(session, grid, category, payload, now, kind="DEMO")
        outcome[(category.value, result.status)] += 1
    await name_sources(session)

    scored: RecalcOutcome | None = None
    if recalculate:
        scored = await run_recalculation(session, grid, now)
    summary = {
        "records": len(records),
        "by_category": {c: {s: n for (cc, s), n in outcome.items() if cc == c}
                        for c in sorted({c for c, _ in outcome})},
        "rejected": outcome_total(outcome, "REJECTED"),
        "scored_cells": len(scored.scores) if scored else 0,
        "alerts_created": len(scored.alerts) if scored else 0,
    }
    if summary["rejected"]:
        log.error("demo seed produced rejected records: %s", dict(outcome))
    return summary, scored


def outcome_total(outcome: Counter[tuple[str, str]], status: str) -> int:
    return sum(n for (_, s), n in outcome.items() if s == status)
