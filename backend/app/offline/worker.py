"""Spool worker: takes due records from the spool and hands them to the ingestion pipeline."""
import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.geospatial.service import GridContext
from app.ingestion.payloads import Category
from app.ingestion.providers import ProviderUnavailableError
from app.ingestion.service import IngestionResult, ingest
from app.offline.spool import (
    DATABASE_UNAVAILABLE,
    PROCESSING_ERROR,
    STALE_SOURCE_DATA,
    UPSTREAM_UNAVAILABLE,
    Spool,
    SpoolRecord,
)
from app.risk_engine.orchestrator import RecalcQueue

log = logging.getLogger(__name__)

Handler = Callable[[Category, dict, str], Awaitable[IngestionResult]]
WIDE_IMPACT = (Category.WATER_LEVEL, Category.ELEVATION)


def classify_failure(exc: BaseException) -> str:
    """Map an exception to one of the R8.5 failure classes."""
    if isinstance(exc, ProviderUnavailableError):
        return UPSTREAM_UNAVAILABLE
    if isinstance(exc, OSError | TimeoutError | OperationalError | InterfaceError):
        return DATABASE_UNAVAILABLE
    return PROCESSING_ERROR


def make_db_handler(sessions: async_sessionmaker[AsyncSession], grid: GridContext,
                    queue: RecalcQueue | None = None) -> Handler:
    """Handler that ingests one record in its own transaction and marks the grid dirty."""
    async def handle(category: Category, payload: dict, event_id: str) -> IngestionResult:
        async with sessions() as session:
            result = await ingest(session, grid, category, payload, datetime.now(UTC),
                                  kind="SPOOL", event_id=event_id)
            await session.commit()
        if queue is not None and result.status == "ACCEPTED" and result.h3_index:
            if category in WIDE_IMPACT:  # a gauge reaches neighbours; elevation sets the range
                queue.mark(list(grid.id_to_h3))
            else:
                queue.mark([grid.h3_to_id[result.h3_index]])
        return result
    return handle


class SpoolWorker:
    def __init__(self, spool: Spool, handler: Handler, poll_seconds: float = 2.0,
                 batch_size: int = 50) -> None:
        self.spool = spool
        self.handler = handler
        self.poll_seconds = poll_seconds
        self.batch_size = batch_size

    async def run_once(self, now: datetime | None = None) -> dict[str, int]:
        """Process every due record once. Returns counts by outcome."""
        now = now or datetime.now(UTC)
        stats = {"processed": 0, "failed": 0, "dead": 0}
        records = await asyncio.to_thread(self.spool.due, now, self.batch_size)
        for rec in records:
            outage = await self._process(rec, now, stats)
            if outage:  # database is down: the rest of the batch would fail the same way
                break
        return stats

    async def _process(self, rec: SpoolRecord, now: datetime, stats: dict[str, int]) -> bool:
        """Returns True when the failure was a database outage."""
        try:
            result = await self.handler(Category(rec.category), rec.payload, rec.event_id)
        except Exception as exc:  # noqa: BLE001 - every failure must be recorded, not raised
            failure = classify_failure(exc)
            updated = await asyncio.to_thread(
                self.spool.mark_failed, rec.event_id, now, failure,
                f"{type(exc).__name__}: {exc}")
            stats["dead" if updated.state == "DEAD" else "failed"] += 1
            log.warning("spool record %s failed class=%s attempts=%d state=%s", rec.event_id,
                        failure, updated.attempts, updated.state)
            return failure == DATABASE_UNAVAILABLE
        # REJECTED is a final answer (it is already recorded in ingestion_events), so retrying
        # would only repeat it. DUPLICATE means an earlier attempt succeeded before a crash.
        await asyncio.to_thread(self.spool.mark_processed, rec.event_id, now, result.status,
                                STALE_SOURCE_DATA if result.stale else None)
        stats["processed"] += 1
        return False

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:  # noqa: BLE001 - the worker must survive a bad cycle
                log.exception("spool worker cycle failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                pass
