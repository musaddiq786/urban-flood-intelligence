"""Demo scenario, seed command, simulator and the /demo endpoints."""
import asyncio
import random
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.demo.scenario import SOURCE_NAMES, build_scenario, tier_for_distance
from app.demo.seed import DemoModeRequired, seed_demo, station_cell
from app.demo.simulator import PERIOD, Simulator, simulate_tick, storm_factor
from app.ingestion.payloads import PAYLOAD_MODELS, Category
from app.models import DataSource, IngestionEvent, RiskScore
from app.offline.worker import SpoolWorker, make_db_handler

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
B = "/api/v1"


def demo_settings(**kw) -> Settings:
    return Settings(jwt_secret="x" * 40, app_env="development", app_mode="demo", **kw)


@pytest.fixture
def scenario_inputs(grid, city_cfg):
    cell, station = station_cell(grid, city_cfg)
    return sorted(grid.h3_to_id), cell, station


# ---------------- scenario (pure) ----------------
def test_scenario_is_deterministic(scenario_inputs):
    cells, center, station = scenario_inputs
    a = build_scenario(cells, center, station, NOW, seed=42)
    assert a == build_scenario(cells, center, station, NOW, seed=42)
    assert a != build_scenario(cells, center, station, NOW, seed=43)


def test_scenario_covers_all_six_data_types_and_is_all_synthetic(scenario_inputs):
    cells, center, station = scenario_inputs
    records = build_scenario(cells, center, station, NOW)
    assert {c for c, _ in records} == set(Category)
    assert len(cells) >= 40
    assert all(p["is_synthetic"] is True and p["source"].startswith("demo-") for _, p in records)
    assert {p["source"] for _, p in records} <= set(SOURCE_NAMES)
    assert all("SIMULATED" in SOURCE_NAMES[s] or "DEMO" in SOURCE_NAMES[s]
               for s in {p["source"] for _, p in records})


def test_every_record_passes_the_real_payload_validation(scenario_inputs):
    cells, center, station = scenario_inputs
    for category, payload in build_scenario(cells, center, station, NOW):
        PAYLOAD_MODELS[category](**payload)  # raises if invalid


def test_nothing_is_dated_in_the_future(scenario_inputs):
    cells, center, station = scenario_inputs
    assert all(datetime.fromisoformat(p["observed_at"]) <= NOW
               for _, p in build_scenario(cells, center, station, NOW))


def test_storm_is_strongest_next_to_the_gauge():
    assert [tier_for_distance(d) for d in (0, 1, 2, 3, 4, 5, 9)] == [
        "severe", "severe", "heavy", "moderate", "moderate", "light", "light"]


def test_scenario_needs_a_water_station(grid, city_cfg):
    from app.demo.seed import station_cell as sc
    broken = city_cfg.model_copy(update={"water_stations": []})
    with pytest.raises(ValueError, match="water station"):
        sc(grid, broken)


# ---------------- seeding through the real ingestion service ----------------
async def test_seed_loads_everything_and_scores_every_cell(sessions, grid, city_cfg):
    async with sessions() as s:
        summary, outcome = await seed_demo(s, grid, city_cfg, demo_settings(), NOW)
        await s.commit()
    assert summary["rejected"] == 0
    assert set(summary["by_category"]) == {c.value for c in Category}
    assert summary["scored_cells"] == len(grid.id_to_h3) >= 40
    assert outcome is not None and summary["alerts_created"] == len(outcome.alerts) > 0

    async with sessions() as s:
        rows = (await s.execute(select(RiskScore.category, func.count()).group_by(
            RiskScore.category))).all()
    counts = dict(rows)
    for category in ("LOW", "MODERATE", "HIGH", "CRITICAL"):
        assert counts.get(category, 0) > 0, f"no {category} cell in the demo: {counts}"
    # a believable spread, not a wall of red
    assert counts.get("CRITICAL", 0) < len(grid.id_to_h3) / 3


async def test_seeded_data_has_a_mix_of_confidence(sessions, grid, city_cfg):
    async with sessions() as s:
        await seed_demo(s, grid, city_cfg, demo_settings(), NOW)
        await s.commit()
        low = (await s.execute(select(func.count()).select_from(RiskScore).where(
            RiskScore.low_confidence.is_(True)))).scalar_one()
        total = (await s.execute(select(func.count()).select_from(RiskScore))).scalar_one()
    assert 0 < low < total  # both well-supported and thin-data cells exist


async def test_seed_is_idempotent_for_the_same_moment(sessions, grid, city_cfg):
    async with sessions() as s:
        await seed_demo(s, grid, city_cfg, demo_settings(), NOW, recalculate=False)
        await s.commit()
    async with sessions() as s:
        again, _ = await seed_demo(s, grid, city_cfg, demo_settings(), NOW, recalculate=False)
        await s.commit()
    statuses = Counter(st for per in again["by_category"].values() for st in per)
    assert set(statuses) == {"DUPLICATE"}


async def test_seed_names_demo_sources_and_marks_them_synthetic(sessions, grid, city_cfg):
    async with sessions() as s:
        await seed_demo(s, grid, city_cfg, demo_settings(), NOW)
        await s.commit()
        sources = (await s.execute(select(DataSource))).scalars().all()
    assert len(sources) == 6 and all(src.is_synthetic for src in sources)
    assert all("(synthetic)" in src.name for src in sources)


@pytest.mark.parametrize("kw", [{"app_env": "production", "app_mode": "demo"},
                                {"app_env": "development", "app_mode": "production"}])
async def test_seed_refuses_outside_demo_mode_and_writes_nothing(sessions, grid, city_cfg, kw):
    bad = Settings(jwt_secret="x" * 40, **kw)
    async with sessions() as s:
        with pytest.raises(DemoModeRequired):
            await seed_demo(s, grid, city_cfg, bad, NOW)
        assert (await s.execute(select(func.count()).select_from(IngestionEvent))).scalar_one() == 0


# ---------------- simulator ----------------
def test_storm_builds_peaks_and_eases_then_repeats():
    curve = [storm_factor(t) for t in range(PERIOD)]
    peak = curve.index(max(curve))
    assert curve[0] < 0.2 and curve[peak] > 1.1 and 8 <= peak <= 16
    assert curve[:peak] == sorted(curve[:peak])
    assert curve[peak:] == sorted(curve[peak:], reverse=True)
    assert storm_factor(PERIOD) == storm_factor(0)


def test_simulated_readings_follow_the_storm_and_are_valid(scenario_inputs):
    cells, center, station = scenario_inputs

    def run(seed):
        rng, acc = random.Random(seed), {}
        return [simulate_tick(cells, center, station, t, NOW + timedelta(seconds=t), rng, acc)
                for t in range(PERIOD)]

    ticks = run(7)
    assert ticks == run(7)
    for records in ticks:
        for category, payload in records:
            PAYLOAD_MODELS[category](**payload)
            assert payload["is_synthetic"] is True
            assert payload["source"].startswith("demo-simulator")

    def rain_at(t, cell):
        return next(p["intensity_mm_per_hr"] for c, p in ticks[t]
                    if c is Category.RAINFALL and p["h3_index"] == cell)

    far = max(cells, key=lambda c: abs(int(c, 16) - int(center, 16)))
    assert rain_at(PERIOD // 2, center) > rain_at(0, center) * 3
    assert rain_at(PERIOD // 2, center) > rain_at(PERIOD // 2, far)
    levels = [p["level_m"] for r in ticks for c, p in r if c is Category.WATER_LEVEL]
    assert max(levels) > station["danger_level_m"] * 0.9 and min(levels) < 2.0
    assert any(c is Category.COMPLAINT for r in ticks for c, _ in r)


async def test_simulator_goes_through_the_normal_pipeline(api, sessions, grid, city_cfg):
    rt = api.rt
    sim = Simulator(rt)
    cell, station = station_cell(grid, city_cfg)
    cells, rng, acc = sorted(grid.h3_to_id), random.Random(1), {}
    n = await sim.tick_once(cells, cell, station, datetime.now(UTC), rng, acc)
    assert n >= len(cells) + 1 and sim.ticks == 1
    assert rt.spool.health(NOW)["counts"]["PENDING"] == n  # queued like a POST would be

    handler = make_db_handler(sessions, grid, rt.queue)
    worker = SpoolWorker(rt.spool, handler)
    processed = 0
    while (stats := await worker.run_once())["processed"]:  # batches of 50
        processed += stats["processed"]
        assert stats["failed"] == 0
    assert processed == n
    async with sessions() as s:
        accepted = (await s.execute(select(func.count()).select_from(IngestionEvent).where(
            IngestionEvent.status == "ACCEPTED"))).scalar_one()
        sources = {x.key: x.name for x in (await s.execute(select(DataSource))).scalars()}
    assert accepted == n
    assert {"demo-simulator-rain", "demo-simulator-river"} <= set(sources)
    assert all(name.startswith("SIMULATED") and name.endswith("(synthetic)")
               for name in sources.values())


async def test_simulator_refuses_to_start_outside_demo_mode(api, monkeypatch):
    monkeypatch.setattr(api.rt.settings, "app_env", "production")
    with pytest.raises(DemoModeRequired):
        await api.rt.simulator.start(5)
    assert not api.rt.simulator.running


async def test_simulator_validates_interval_and_runs_in_the_background(api):
    sim = api.rt.simulator
    with pytest.raises(ValueError):
        await sim.start(0.1)
    await sim.start(1)
    try:
        assert sim.running
        with pytest.raises(RuntimeError):
            await sim.start(1)
        for _ in range(50):
            if sim.ticks >= 2:
                break
            await asyncio.sleep(0.1)
        assert sim.ticks >= 1 and sim.status()["running"]
    finally:
        await sim.stop()
    assert not sim.running and api.rt.spool.health(NOW)["counts"]["PENDING"] > 0


# ---------------- API ----------------
async def test_demo_endpoints_are_admin_only(api, make_user):
    for role in ("VIEWER", "OPERATOR"):
        headers, _ = await make_user(role, f"{role.lower()}@example.com")
        for path in ("/demo/seed", "/demo/simulator/start", "/demo/simulator/stop"):
            r = await api.post(B + path, headers=headers, json={})
            assert r.status_code == 403, (role, path)
    anon = await api.post(f"{B}/demo/seed")
    assert anon.status_code == 401


async def test_seed_endpoint_loads_demo_data_and_audits_it(api, make_user):
    admin, _ = await make_user("ADMIN")
    r = await api.post(f"{B}/demo/seed", headers=admin)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["rejected"] == 0 and data["scored_cells"] >= 40
    summary = (await api.get(f"{B}/dashboard/summary", headers=admin)).json()["data"]
    for c in ("LOW", "MODERATE", "HIGH", "CRITICAL"):
        assert summary["risk_counts"][c] > 0
    assert summary["sources"]["total"] == 6
    log = (await api.get(f"{B}/system/audit-logs?action=demo.seed", headers=admin)).json()
    assert log["meta"]["total"] == 1
    assert any(e.type == "risk_update" for e in api.rt.bus._buffer)  # live clients are told


async def test_demo_endpoints_are_blocked_in_production(api, make_user, monkeypatch):
    admin, _ = await make_user("ADMIN")
    monkeypatch.setattr(api.rt.settings, "app_env", "production")
    for path, body in (("/demo/seed", None), ("/demo/simulator/start", {"interval_seconds": 5}),
                       ("/demo/simulator/stop", None)):
        r = await api.post(B + path, headers=admin, json=body)
        assert r.status_code == 403 and r.json()["error"]["code"] == "DEMO_MODE_REQUIRED"
    status = (await api.get(f"{B}/demo/simulator", headers=admin)).json()["data"]
    assert status["available"] is False


async def test_simulator_start_stop_endpoints(api, make_user):
    admin, _ = await make_user("ADMIN")
    viewer, _ = await make_user("VIEWER")
    idle = (await api.get(f"{B}/demo/simulator", headers=viewer)).json()["data"]
    assert idle["available"] is True and idle["running"] is False and "SIMULATED" in idle["label"]

    bad = await api.post(f"{B}/demo/simulator/start", headers=admin, json={"interval_seconds": 0})
    assert bad.status_code == 422
    started = await api.post(f"{B}/demo/simulator/start", headers=admin,
                             json={"interval_seconds": 5})
    assert started.status_code == 200 and started.json()["data"]["running"] is True
    again = await api.post(f"{B}/demo/simulator/start", headers=admin, json={})
    assert again.status_code == 409 and again.json()["error"]["code"] == "SIMULATOR_RUNNING"
    stopped = await api.post(f"{B}/demo/simulator/stop", headers=admin)
    assert stopped.json()["data"]["running"] is False
    actions = (await api.get(f"{B}/system/audit-logs", headers=admin)).json()["data"]
    assert {"demo.simulator_start", "demo.simulator_stop"} <= {a["action"] for a in actions}
