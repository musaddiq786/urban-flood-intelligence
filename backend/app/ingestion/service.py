"""Store validated observations. This is the single write path for all six categories.

Outcome of ingest():
  ACCEPTED  - new valid record stored
  DUPLICATE - same idempotency key seen before; nothing written
  REJECTED  - failed validation; kept in ingestion_events with the reasons
The caller owns the transaction (commit/rollback).
"""
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.geospatial.service import GridContext
from app.ingestion.payloads import Category
from app.ingestion.source_names import SOURCE_NAMES
from app.ingestion.validation import Rejection, validate_observation
from app.models import (
    CitizenComplaint,
    DataSource,
    DrainageObservation,
    ElevationObservation,
    HistoricalFloodEvent,
    IngestionEvent,
    RainfallObservation,
    WaterLevelObservation,
)

log = logging.getLogger(__name__)

OBSERVATION_MODELS = {
    Category.RAINFALL: RainfallObservation,
    Category.WATER_LEVEL: WaterLevelObservation,
    Category.ELEVATION: ElevationObservation,
    Category.DRAINAGE: DrainageObservation,
    Category.HISTORICAL_FLOOD: HistoricalFloodEvent,
    Category.COMPLAINT: CitizenComplaint,
}

# Seconds after which a reading from a *live* category is considered stale.
# Static categories (elevation, history) and slow-changing drainage never go "stale" on arrival.
LIVE_MAX_AGE_SECONDS = {
    Category.RAINFALL: 3600,
    Category.WATER_LEVEL: 7200,
    Category.COMPLAINT: 6 * 3600,
}
DEFAULT_MAX_AGE_SECONDS = 365 * 24 * 3600


@dataclass
class IngestionResult:
    status: str  # ACCEPTED | DUPLICATE | REJECTED
    event_id: str
    category: Category
    h3_index: str | None = None
    reasons: list[dict] = field(default_factory=list)
    stale: bool = False

    def as_dict(self) -> dict:
        return {"status": self.status, "event_id": self.event_id,
                "category": self.category.value, "h3_index": self.h3_index,
                "reasons": self.reasons, "stale": self.stale}


async def get_or_create_source(session: AsyncSession, key: str, category: Category,
                               kind: str, is_synthetic: bool) -> DataSource:
    src = (await session.execute(select(DataSource).where(DataSource.key == key))
           ).scalar_one_or_none()
    if src is None:
        src = DataSource(key=key, name=SOURCE_NAMES.get(key, key), category=category.value,
                         kind=kind, is_synthetic=is_synthetic,
                         max_age_seconds=LIVE_MAX_AGE_SECONDS.get(category,
                                                                  DEFAULT_MAX_AGE_SECONDS))
        session.add(src)
        await session.flush()
    return src


async def record_source_error(session: AsyncSession, key: str, category: Category, kind: str,
                              message: str, now: datetime) -> None:
    """Count a failure against a source (used for rejects and unreachable providers)."""
    src = await get_or_create_source(session, key, category, kind, False)
    src.error_count += 1
    src.last_error_at = now
    src.last_error = message[:500]


async def ingest(session: AsyncSession, grid: GridContext, category: Category, raw: dict,
                 now: datetime, kind: str = "REST", event_id: str | None = None
                 ) -> IngestionResult:
    event_id = event_id or uuid.uuid4().hex
    outcome = validate_observation(category, raw, grid.mapper, now)

    raw_source = raw.get("source")
    source_key = raw_source if isinstance(raw_source, str) and 0 < len(raw_source) <= 64 else None

    if isinstance(outcome, Rejection):
        source = (await get_or_create_source(session, source_key, category, kind, False)
                  if source_key else None)
        session.add(IngestionEvent(event_id=event_id, idempotency_key=f"rejected:{event_id}",
                                   category=category.value, source_id=source.id if source else None,
                                   status="REJECTED", reason=outcome.summary(),
                                   raw_payload=_jsonable(raw)))
        if source:
            source.error_count += 1
            source.last_error_at = now
            source.last_error = outcome.summary()
        await session.flush()
        return IngestionResult("REJECTED", event_id, category, reasons=outcome.reasons)

    dup = (await session.execute(select(IngestionEvent.event_id).where(
        IngestionEvent.idempotency_key == outcome.idempotency_key))).scalar_one_or_none()
    if dup:
        return IngestionResult("DUPLICATE", dup, category, outcome.h3_index)

    source = await get_or_create_source(session, outcome.source, category, kind,
                                        outcome.is_synthetic)
    age = (now - outcome.observed_at).total_seconds()
    stale = category in LIVE_MAX_AGE_SECONDS and age > source.max_age_seconds
    try:
        async with session.begin_nested():  # savepoint: a race loser rolls back only itself
            event = IngestionEvent(event_id=event_id, idempotency_key=outcome.idempotency_key,
                                   category=category.value, source_id=source.id,
                                   status="ACCEPTED", raw_payload=_jsonable(raw))
            session.add(event)
            await session.flush()
            session.add(OBSERVATION_MODELS[category](
                grid_id=grid.h3_to_id[outcome.h3_index], source_id=source.id,
                observed_at=outcome.observed_at, received_at=now, event_id=event_id,
                validation_status="STALE" if stale else "VALID",
                is_synthetic=outcome.is_synthetic, **outcome.values))
            await session.flush()
    except IntegrityError:
        return IngestionResult("DUPLICATE", event_id, category, outcome.h3_index)

    source.last_success_at = now
    if source.last_record_at is None or outcome.observed_at > source.last_record_at:
        source.last_record_at = outcome.observed_at
    return IngestionResult("ACCEPTED", event_id, category, outcome.h3_index, stale=stale)


def _jsonable(raw: dict) -> dict:
    """raw_payload is stored as JSONB; make sure datetimes etc. are serialisable."""
    import json
    return json.loads(json.dumps(raw, default=str))


def freshness_seconds(now: datetime, last: datetime | None) -> float | None:
    return None if last is None else max(0.0, (now - last).total_seconds())


