"""Ingestion against a real PostGIS database."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.geospatial.service import sync_city_grid
from app.ingestion.payloads import Category
from app.ingestion.providers import DataProvider, MockRainfallProvider, ProviderUnavailableError
from app.ingestion.runner import import_csv, run_provider_once
from app.ingestion.service import ingest
from app.models import (
    CitizenComplaint,
    DataSource,
    GridCell,
    IngestionEvent,
    RainfallObservation,
)

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


def rain(**over):
    base = {"source": "gauge-1", "observed_at": "2026-07-01T11:30:00+00:00", "lat": 19.07,
            "lon": 72.875, "intensity_mm_per_hr": 12.0, "accumulated_mm": 30.0}
    base.update(over)
    return base


async def count(session, model):
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_grid_sync_is_idempotent(sessions, city_cfg):
    async with sessions() as s:
        await sync_city_grid(s, city_cfg)
        await sync_city_grid(s, city_cfg)
        await s.commit()
        assert await count(s, GridCell) >= 40


async def test_valid_record_is_stored_with_source_health(sessions, grid):
    async with sessions() as s:
        res = await ingest(s, grid, Category.RAINFALL, rain(), NOW)
        await s.commit()
        assert res.status == "ACCEPTED"
        obs = (await s.execute(select(RainfallObservation))).scalar_one()
        assert obs.intensity_mm_per_hr == 12.0 and obs.validation_status == "VALID"
        src = (await s.execute(select(DataSource))).scalar_one()
        assert src.key == "gauge-1" and src.last_success_at == NOW and src.error_count == 0


async def test_duplicate_is_ignored(sessions, grid):
    async with sessions() as s:
        first = await ingest(s, grid, Category.RAINFALL, rain(), NOW)
        second = await ingest(s, grid, Category.RAINFALL, rain(), NOW)
        await s.commit()
        assert (first.status, second.status) == ("ACCEPTED", "DUPLICATE")
        assert second.event_id == first.event_id
        assert await count(s, RainfallObservation) == 1
        assert await count(s, IngestionEvent) == 1


async def test_client_idempotency_key_dedupes_changed_payload(sessions, grid):
    async with sessions() as s:
        a = await ingest(s, grid, Category.RAINFALL, rain(idempotency_key="abc"), NOW)
        b = await ingest(s, grid, Category.RAINFALL,
                         rain(idempotency_key="abc", intensity_mm_per_hr=99), NOW)
        await s.commit()
        assert (a.status, b.status) == ("ACCEPTED", "DUPLICATE")
        assert await count(s, RainfallObservation) == 1


async def test_rejected_record_is_kept_for_audit_and_counts_as_error(sessions, grid):
    async with sessions() as s:
        res = await ingest(s, grid, Category.RAINFALL, rain(intensity_mm_per_hr=-3), NOW)
        await s.commit()
        assert res.status == "REJECTED" and res.reasons[0]["field"] == "intensity_mm_per_hr"
        ev = (await s.execute(select(IngestionEvent))).scalar_one()
        assert ev.status == "REJECTED" and "intensity" in ev.reason
        assert await count(s, RainfallObservation) == 0
        assert (await s.execute(select(DataSource))).scalar_one().error_count == 1


async def test_stale_record_is_stored_but_flagged(sessions, grid):
    async with sessions() as s:
        old = rain(observed_at="2026-07-01T04:00:00+00:00")  # 8h old, limit is 1h
        res = await ingest(s, grid, Category.RAINFALL, old, NOW)
        await s.commit()
        assert res.status == "ACCEPTED" and res.stale
        obs = (await s.execute(select(RainfallObservation))).scalar_one()
        assert obs.validation_status == "STALE"


async def test_complaint_stored_unverified_by_default(sessions, grid):
    async with sessions() as s:
        raw = {"source": "citizen-app", "observed_at": "2026-07-01T11:50:00+00:00",
               "lat": 19.07, "lon": 72.875, "category": "WATERLOGGING"}
        await ingest(s, grid, Category.COMPLAINT, raw, NOW)
        await s.commit()
        c = (await s.execute(select(CitizenComplaint))).scalar_one()
        assert c.verification_status == "UNVERIFIED"


async def test_csv_import_reports_each_row(sessions, grid):
    csv = (
        "category,source,observed_at,lat,lon,intensity_mm_per_hr,accumulated_mm\n"
        "RAINFALL,csv-src,2026-07-01T11:00:00+00:00,19.07,72.875,10,20\n"
        "RAINFALL,csv-src,2026-07-01T11:10:00+00:00,19.07,72.875,11,21\n"
        "RAINFALL,csv-src,2026-07-01T11:20:00+00:00,19.07,72.875,12,22\n"
        "RAINFALL,csv-src,2026-07-01T11:20:00+00:00,19.07,72.875,-1,22\n"
        "NONSENSE,csv-src,2026-07-01T11:20:00+00:00,19.07,72.875,1,2\n"
    )
    async with sessions() as s:
        rep = await import_csv(s, grid, csv.encode(), NOW)
        await s.commit()
        assert (rep["accepted"], rep["rejected"], rep["duplicate"]) == (3, 2, 0)
        assert [r["row"] for r in rep["rows"] if r["status"] == "REJECTED"] == [5, 6]
        again = await import_csv(s, grid, csv.encode(), NOW)  # re-upload same file
        assert (again["accepted"], again["duplicate"]) == (0, 3)


class DownProvider(DataProvider):
    key, name, category = "down-provider", "always down", Category.RAINFALL

    async def fetch(self, now):
        raise ProviderUnavailableError("connection refused")


async def test_unreachable_provider_is_recorded_not_raised(sessions, grid):
    res = await run_provider_once(sessions, grid, DownProvider())
    assert res["status"] == "UPSTREAM_UNAVAILABLE"
    async with sessions() as s:
        src = (await s.execute(select(DataSource))).scalar_one()
        assert src.error_count == 1 and "UPSTREAM_UNAVAILABLE" in src.last_error


@pytest.mark.parametrize("n", [3])
async def test_mock_provider_flows_through_pipeline_labelled_synthetic(sessions, grid, n):
    cells = sorted(grid.h3_to_id)[:n]
    res = await run_provider_once(sessions, grid, MockRainfallProvider(cells, seed=7))
    assert res["accepted"] == n
    async with sessions() as s:
        src = (await s.execute(select(DataSource))).scalar_one()
        assert src.is_synthetic and src.kind == "MOCK"
        assert all((await s.execute(select(RainfallObservation.is_synthetic))).scalars())
