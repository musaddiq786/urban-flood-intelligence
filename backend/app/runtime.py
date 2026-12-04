"""Process-wide objects (spool, event bus, limiters, grid cache) and the background loops.

Created lazily, so they exist even where the ASGI lifespan does not run (tests).
"""
import asyncio
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.core.ratelimit import RateLimiter
from app.demo.seed import seed_demo
from app.demo.simulator import Simulator
from app.geospatial.city import CityConfig, load_city_config
from app.geospatial.service import GridContext, load_grid_context, sync_city_grid
from app.offline.spool import Spool
from app.offline.worker import SpoolWorker, make_db_handler
from app.realtime.bus import EventBus
from app.risk_engine.orchestrator import RecalcQueue
from app.services.risk_pipeline import publish_outcome, run_recalculation
from app.services.sources import list_sources

log = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[2]


def resolve_city_path(path: str) -> Path:
    p = Path(path)
    if p.is_absolute() or p.exists():
        return p
    return REPO_ROOT / p


class Runtime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.started_at = time.monotonic()
        self.bus = EventBus(settings.sse_replay_buffer_size)
        self.queue = RecalcQueue()
        self.limiter = RateLimiter(settings.rate_limit_per_minute)
        self.login_limiter = RateLimiter(settings.login_rate_limit_per_minute)
        self.spool = Spool(settings.spool_path, settings.spool_max_attempts,
                           settings.spool_backoff_base_seconds,
                           settings.spool_backoff_cap_seconds)
        self.city: CityConfig = load_city_config(resolve_city_path(settings.city_config_path))
        self._grid: GridContext | None = None
        self._grid_lock = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self.simulator = Simulator(self)
        # Simple in-process counters for /system/metrics (reset when the process restarts).
        self.recalc_metrics: dict = {"count": 0, "total_ms": 0.0, "last_ms": None, "max_ms": 0.0,
                                     "last_at": None}

    @property
    def sessions(self) -> async_sessionmaker[AsyncSession]:
        return get_sessionmaker()

    async def get_grid(self) -> GridContext:
        """Load (and create if missing) the city grid once, then reuse it."""
        if self._grid is None:
            async with self._grid_lock:
                if self._grid is None:
                    async with self.sessions() as s:
                        await sync_city_grid(s, self.city)
                        await s.commit()
                        self._grid = await load_grid_context(s, self.city)
        return self._grid

    # ---- recalculation ----------------------------------------------------------------
    def _record_recalc(self, ms: float, at: datetime) -> None:
        m = self.recalc_metrics
        m["count"] += 1
        m["total_ms"] += ms
        m["last_ms"], m["max_ms"] = round(ms, 1), round(max(m["max_ms"], ms), 1)
        m["last_at"] = at.isoformat()

    async def recalculate(self, grid_ids: list[int] | None = None) -> dict:
        grid = await self.get_grid()
        now = datetime.now(UTC)
        started = time.perf_counter()
        async with self.sessions() as s:
            outcome = await run_recalculation(s, grid, now, grid_ids)
            await s.commit()
        self._record_recalc((time.perf_counter() - started) * 1000, now)
        publish_outcome(self.bus, grid, outcome)
        return {"grids": len(outcome.scores), "alerts_created": len(outcome.alerts),
                "category_changes": len(outcome.changes),
                "calculated_at": now.isoformat()}

    async def seed_demo(self) -> dict:
        """Load the synthetic demo scenario and score it (demo mode only)."""
        grid = await self.get_grid()
        async with self.sessions() as s:
            summary, outcome = await seed_demo(s, grid, self.city, self.settings,
                                               datetime.now(UTC))
            await s.commit()
        if outcome is not None:
            publish_outcome(self.bus, grid, outcome)
        await self.publish_source_health()
        return summary

    async def publish_source_health(self) -> None:
        """Push the current state of every data source to SSE clients."""
        async with self.sessions() as s:
            sources = await list_sources(s, datetime.now(UTC))
        self.bus.publish("source_health", {
            "unhealthy": sum(1 for x in sources if x["status"] in ("ERROR", "STALE")),
            "sources": [{"key": x["key"], "status": x["status"], "category": x["category"],
                         "freshness_seconds": x["freshness_seconds"],
                         "error_count": x["error_count"]} for x in sources]})

    # ---- background loops -------------------------------------------------------------
    def start_background(self) -> None:
        if self._tasks:
            return
        self._stop = asyncio.Event()
        self._tasks = [asyncio.create_task(self._spool_loop(), name="spool-worker"),
                       asyncio.create_task(self._recalc_loop(), name="recalc-loop")]

    async def stop_background(self) -> None:
        await self.simulator.stop()
        self._stop.set()
        for t in self._tasks:
            try:
                await asyncio.wait_for(t, timeout=10)
            except (TimeoutError, asyncio.CancelledError):
                t.cancel()
        self._tasks = []

    async def _spool_loop(self) -> None:
        async def handler(category, payload, event_id):
            grid = await self.get_grid()  # raises a DB error when PostgreSQL is down
            return await make_db_handler(self.sessions, grid, self.queue)(
                category, payload, event_id)

        worker = SpoolWorker(self.spool, handler, self.settings.spool_poll_seconds)
        await worker.run_forever(self._stop)

    async def _recalc_loop(self) -> None:
        """Debounced recalculation of dirty grids plus a periodic full pass (so data ages)."""
        last_full = time.monotonic()
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(),
                                       timeout=self.settings.recalc_debounce_seconds)
                break
            except TimeoutError:
                pass
            ids = self.queue.drain()
            full_due = time.monotonic() - last_full >= self.settings.full_recalc_interval_seconds
            if full_due:
                ids, last_full = [], time.monotonic()
            if not ids and not full_due:
                continue
            try:
                await self.recalculate(ids or None)
                if full_due:  # sources age with time, so report them on every full pass
                    await self.publish_source_health()
            except Exception:  # noqa: BLE001 - keep the loop alive; retry the same grids
                log.exception("background recalculation failed")
                self.queue.mark(ids)


_runtime: Runtime | None = None


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        _runtime = Runtime(get_settings())
    return _runtime


def reset_runtime() -> None:
    """Drop the singleton (tests; also picks up changed settings)."""
    global _runtime
    _runtime = None
