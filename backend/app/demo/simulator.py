"""Storm simulator for demos. Everything it produces is SYNTHETIC and labelled "SIMULATED".

It does not write to the database directly. Each reading is put into the offline spool exactly
like a POST to /ingestion/{category}, so it goes through validation, de-duplication, scoring,
alerts and live updates like real data would.

One storm lasts PERIOD ticks: rain and river level build up, peak mid-way and ease off, then it
starts again. Given the same seed the sequence is the same.
"""
import asyncio
import logging
import math
import random
import time
from datetime import UTC, datetime
from typing import Any

import h3

from app.demo.seed import require_demo, station_cell
from app.ingestion.payloads import Category

log = logging.getLogger(__name__)

PERIOD = 24                  # ticks per storm cycle
HOURS_PER_TICK = 0.25        # each tick pretends 15 minutes passed (for accumulated rain)
SRC_RAIN = "demo-simulator-rain"
SRC_RIVER = "demo-simulator-river"
SRC_REPORTS = "demo-simulator-reports"
MIN_INTERVAL, MAX_INTERVAL = 1.0, 300.0


def storm_factor(tick: int, period: int = PERIOD) -> float:
    """0.1 (calm) rising to 1.25 (peak) and back, repeating every `period` ticks."""
    phase = (tick % period) / period
    return round(0.1 + 1.15 * math.sin(math.pi * phase), 4)


def simulate_tick(cells: list[str], center: str, station: dict, tick: int, now: datetime,
                  rng: random.Random, accumulated: dict[str, float]) -> list[tuple[Category, dict]]:
    """Readings for one tick. `accumulated` carries each cell's rain total between ticks."""
    f = storm_factor(tick)
    if tick % PERIOD == 0:
        accumulated.clear()  # new storm, gauges reset
    base = {"observed_at": now.isoformat(), "is_synthetic": True}
    out: list[tuple[Category, dict]] = []

    for cell in cells:
        weight = max(0.1, 1 - h3.grid_distance(cell, center) / 9)
        intensity = round(min(80.0, 55 * weight * f * rng.uniform(0.85, 1.15)), 1)
        total = accumulated.get(cell, 0.0) + intensity * HOURS_PER_TICK
        accumulated[cell] = round(min(300.0, total), 1)
        out.append((Category.RAINFALL, {**base, "source": SRC_RAIN, "h3_index": cell,
                                        "intensity_mm_per_hr": intensity,
                                        "accumulated_mm": accumulated[cell]}))

    danger = station["danger_level_m"]
    level = round(min(danger * 1.15, 1.0 + 0.85 * danger * min(f, 1.15)), 2)
    out.append((Category.WATER_LEVEL, {**base, "source": SRC_RIVER, "h3_index": center,
                                       "station_id": station["id"], "station_kind": station["kind"],
                                       "level_m": level, "danger_level_m": danger}))

    if f > 0.7 and rng.random() < 0.5:  # people start reporting waterlogging near the peak
        near = [c for c in cells if h3.grid_distance(c, center) <= 2]
        out.append((Category.COMPLAINT, {
            **base, "source": SRC_REPORTS, "h3_index": rng.choice(near),
            "category": rng.choice(["WATERLOGGING", "ROAD_FLOODED"]),
            "verification_status": "UNVERIFIED",
            "text": "Simulated citizen report"}))
    return out


class Simulator:
    """Owns the background loop. `enqueue(category, payload, now)` is the spool's enqueue."""

    def __init__(self, runtime: Any, seed: int = 7) -> None:
        self._rt = runtime
        self._seed = seed
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self.interval = 10.0
        self.ticks = 0
        self.started_at: str | None = None
        self.last_tick_at: str | None = None
        self.last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> dict:
        return {"running": self.running, "interval_seconds": self.interval, "ticks": self.ticks,
                "cycle_length_ticks": PERIOD, "phase": self.ticks % PERIOD,
                "storm_intensity": storm_factor(self.ticks), "started_at": self.started_at,
                "last_tick_at": self.last_tick_at, "last_error": self.last_error,
                "label": "SIMULATED synthetic data"}

    async def start(self, interval: float) -> None:
        require_demo(self._rt.settings)
        if not MIN_INTERVAL <= interval <= MAX_INTERVAL:
            raise ValueError(
                f"interval must be between {MIN_INTERVAL:g} and {MAX_INTERVAL:g} seconds")
        if self.running:
            raise RuntimeError("already running")
        grid = await self._rt.get_grid()
        center, station = station_cell(grid, self._rt.city)
        cells = sorted(grid.h3_to_id)
        self.interval, self.ticks, self.last_error = interval, 0, None
        self.started_at = datetime.now(UTC).isoformat()
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._loop(cells, center, station), name="demo-simulator")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5)
            except (TimeoutError, asyncio.CancelledError):
                self._task.cancel()
        self._task = None

    async def tick_once(self, cells: list[str], center: str, station: dict, now: datetime,
                        rng: random.Random, accumulated: dict[str, float]) -> int:
        records = simulate_tick(cells, center, station, self.ticks, now, rng, accumulated)
        for category, payload in records:
            await asyncio.to_thread(self._rt.spool.enqueue, category.value, payload, now)
        self.ticks += 1
        self.last_tick_at = now.isoformat()
        return len(records)

    async def _loop(self, cells: list[str], center: str, station: dict) -> None:
        rng = random.Random(self._seed)
        accumulated: dict[str, float] = {}
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                await self.tick_once(cells, center, station, datetime.now(UTC), rng, accumulated)
            except Exception as exc:  # noqa: BLE001 - keep simulating; show the error in status
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("simulator tick failed")
            delay = max(0.0, self.interval - (time.monotonic() - started))
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except TimeoutError:
                pass
