"""Batch entry points built on ingest(): CSV import and provider polling."""
import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.geospatial.service import GridContext
from app.ingestion.csv_import import parse_csv
from app.ingestion.providers import DataProvider, ProviderUnavailableError
from app.ingestion.service import IngestionResult, get_or_create_source, ingest, record_source_error

log = logging.getLogger(__name__)


async def import_csv(session: AsyncSession, grid: GridContext, content: bytes,
                     now: datetime) -> dict:
    """Ingest every row. Bad rows never stop good rows. Returns a per-row report."""
    rows = parse_csv(content)
    report = []
    counts = {"ACCEPTED": 0, "DUPLICATE": 0, "REJECTED": 0}
    for row in rows:
        if row.category is None:
            counts["REJECTED"] += 1
            report.append({"row": row.row_number, "status": "REJECTED",
                           "reasons": [{"field": "category", "message": row.error}]})
            continue
        res: IngestionResult = await ingest(session, grid, row.category, row.raw, now, kind="CSV")
        counts[res.status] += 1
        item = {"row": row.row_number, "status": res.status, "event_id": res.event_id}
        if res.reasons:
            item["reasons"] = res.reasons
        report.append(item)
    return {"total": len(rows), **{k.lower(): v for k, v in counts.items()}, "rows": report}


async def run_provider_once(sessions: async_sessionmaker[AsyncSession], grid: GridContext,
                            provider: DataProvider) -> dict:
    """Poll one provider. If upstream is down, record it on the source and carry on."""
    now = datetime.now(UTC)
    async with sessions() as session:
        try:
            records = await provider.fetch(now)
        except ProviderUnavailableError as exc:
            await record_source_error(session, provider.key, provider.category, "PROVIDER",
                                      f"UPSTREAM_UNAVAILABLE: {exc}", now)
            await session.commit()
            log.warning("provider %s unavailable: %s", provider.key, exc)
            return {"provider": provider.key, "status": "UPSTREAM_UNAVAILABLE", "records": 0}
        await get_or_create_source(session, provider.key, provider.category,
                                   "MOCK" if provider.is_synthetic else "PROVIDER",
                                   provider.is_synthetic)
        accepted = 0
        for rec in records:
            res = await ingest(session, grid, rec.category, rec.payload, now,
                               kind="MOCK" if provider.is_synthetic else "PROVIDER")
            accepted += res.status == "ACCEPTED"
        await session.commit()
        return {"provider": provider.key, "status": "OK", "records": len(records),
                "accepted": accepted}


async def provider_loop(sessions: async_sessionmaker[AsyncSession], grid: GridContext,
                        provider: DataProvider, interval_seconds: float,
                        stop: asyncio.Event) -> None:
    """Run a provider on a fixed interval until `stop` is set."""
    while not stop.is_set():
        try:
            await run_provider_once(sessions, grid, provider)
        except Exception:  # keep the loop alive; the error is logged with traceback
            log.exception("provider %s run failed", provider.key)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            pass
