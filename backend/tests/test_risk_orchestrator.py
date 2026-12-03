"""Risk orchestrator against a real database."""
from datetime import UTC, datetime

from sqlalchemy import func, select, update

from app.ingestion.payloads import Category
from app.ingestion.service import ingest
from app.models import RiskModelConfiguration, RiskScore
from app.risk_engine.orchestrator import RecalcQueue, load_active_config, recalculate

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


def obs(grid, idx=0, **fields):
    h = sorted(grid.h3_to_id)[idx]
    return {"source": "demo", "observed_at": "2026-07-01T11:55:00+00:00", "h3_index": h,
            "is_synthetic": True, **fields}


async def feed(s, grid, idx, rain=(40, 150)):
    await ingest(s, grid, Category.RAINFALL,
                 obs(grid, idx, intensity_mm_per_hr=rain[0], accumulated_mm=rain[1]), NOW)
    await ingest(s, grid, Category.ELEVATION,
                 obs(grid, idx, elevation_m=2.0, elevation_source="demo-dem"), NOW)
    await ingest(s, grid, Category.DRAINAGE,
                 obs(grid, idx, capacity_score=30, condition="POOR", blocked=True), NOW)


async def test_default_config_created_once_and_loaded(sessions, grid):
    async with sessions() as s:
        cfg, th, cid, tid = await load_active_config(s)
        cfg2, _, cid2, _ = await load_active_config(s)
        await s.commit()
        assert cfg.weights["rainfall"] == 30 and th.high_max == 74 and cid == cid2


async def test_every_grid_gets_a_score_and_empty_grids_are_no_data(sessions, grid):
    async with sessions() as s:
        await feed(s, grid, 0)
        stored = await recalculate(s, grid, NOW)
        await s.commit()
        assert len(stored) == len(grid.id_to_h3)
        by_cat = {}
        for row, _ in stored:
            by_cat.setdefault(row.category, 0)
            by_cat[row.category] += 1
        assert by_cat["NO_DATA"] == len(grid.id_to_h3) - 1
        scored = next(r for r, _ in stored if r.category != "NO_DATA")
        assert scored.score is not None and scored.explanation["en"] and scored.explanation["mr"]
        assert scored.is_synthetic
        assert scored.inputs_snapshot["rainfall"]["intensity_mm_per_hr"] == 40


async def test_stored_score_references_config_and_is_reproducible(sessions, grid):
    async with sessions() as s:
        await feed(s, grid, 0)
        (row, res), = await recalculate(s, grid, NOW, grid_ids=[grid.h3_to_id[sorted(
            grid.h3_to_id)[0]]])
        await s.commit()
        assert row.config_id and row.threshold_id and row.model_version == "1.0"
        assert row.factors == res.factors


async def test_changing_weights_changes_next_score(sessions, grid):
    gid = grid.h3_to_id[sorted(grid.h3_to_id)[0]]
    async with sessions() as s:
        await feed(s, grid, 0, rain=(50, 200))
        (before, _), = await recalculate(s, grid, NOW, [gid])
        await s.execute(update(RiskModelConfiguration).values(is_active=False))
        s.add(RiskModelConfiguration(
            version=2, is_active=True,
            weights={"rainfall": 70, "water_level": 5, "elevation": 5, "drainage": 10,
                     "historical": 5, "complaints": 5},
            factor_params=(await load_active_config_params(s))))
        await s.flush()
        (after, _), = await recalculate(s, grid, NOW, [gid])
        await s.commit()
        assert after.score != before.score and after.config_id != before.config_id
        assert (await s.execute(select(func.count()).select_from(RiskScore))).scalar_one() == 2


async def load_active_config_params(s):
    from app.risk_engine.config import FactorParams
    return FactorParams().model_dump()


async def test_water_station_influences_nearby_cells_only(sessions, grid):
    import h3
    cells = sorted(grid.h3_to_id)
    station_cell = cells[len(cells) // 2]
    near = next(c for c in cells if c != station_cell and h3.grid_distance(c, station_cell) == 1)
    far = next(c for c in cells if h3.grid_distance(c, station_cell) > 3)
    async with sessions() as s:
        await ingest(s, grid, Category.WATER_LEVEL, {
            "source": "gauge", "observed_at": "2026-07-01T11:55:00+00:00",
            "h3_index": station_cell, "station_id": "ST1", "station_kind": "RIVER",
            "level_m": 3.9, "danger_level_m": 4.0}, NOW)
        out = {row.grid_id: row for row, _ in await recalculate(s, grid, NOW)}
        await s.commit()
        assert out[grid.h3_to_id[near]].category != "NO_DATA"
        assert out[grid.h3_to_id[far]].category == "NO_DATA"


def test_recalc_queue_coalesces_bursts():
    q = RecalcQueue()
    for _ in range(100):
        q.mark([3, 1, 2])
    assert len(q) == 3 and q.drain() == [1, 2, 3] and len(q) == 0

