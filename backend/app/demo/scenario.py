"""Deterministic SYNTHETIC demo scenario (no database, no clock: everything is passed in).

The same inputs always give the same records, so a demo is repeatable and testable.
Everything is labelled synthetic: sources start with "demo-" and every record has
`is_synthetic=True`. Nothing here is real measurement data.

Shape of the story: a storm sits over the Mithi River gauge. Cells near the gauge get heavy
rain, low ground, poor drains and past floods. Cells far away are calm and well drained.
"""
import random
from dataclasses import dataclass
from datetime import datetime, timedelta

import h3

from app.ingestion.payloads import Category
from app.ingestion.source_names import SOURCE_NAMES  # noqa: F401  (re-exported)

SRC_RAIN = "demo-rain-gauges"
SRC_WATER = "demo-river-gauge"
SRC_DEM = "demo-elevation-model"
SRC_DRAIN = "demo-drainage-survey"
SRC_HISTORY = "demo-flood-archive"
SRC_COMPLAINTS = "demo-citizen-reports"

# Friendly names shown on the Data sources page live in app.ingestion.source_names.


@dataclass(frozen=True)
class Tier:
    name: str
    rain: tuple[float, float]       # mm per hour
    accumulated: tuple[float, float]  # mm
    elevation: tuple[float, float]  # metres
    capacity: tuple[float, float]   # drainage capacity score
    conditions: tuple[str, ...]
    blocked_chance: float


TIERS = {
    "severe": Tier("severe", (40, 50), (150, 190), (1.0, 3.0), (10, 30), ("FAILED", "POOR"), 0.8),
    "heavy": Tier("heavy", (25, 35), (90, 120), (3.0, 5.0), (30, 45), ("POOR",), 0.4),
    "moderate": Tier("moderate", (10, 18), (40, 70), (5.0, 9.0), (50, 70), ("FAIR",), 0.1),
    "light": Tier("light", (0, 5), (0, 15), (9.0, 22.0), (80, 95), ("GOOD",), 0.0),
}


def tier_for_distance(distance: int) -> str:
    """How many H3 rings away from the gauge cell decides how bad the (synthetic) storm is."""
    if distance <= 1:
        return "severe"
    if distance <= 2:
        return "heavy"
    if distance <= 4:
        return "moderate"
    return "light"


def _u(rng: random.Random, lo_hi: tuple[float, float], digits: int = 1) -> float:
    return round(rng.uniform(*lo_hi), digits)


def build_scenario(cells: list[str], station_cell: str, station: dict, now: datetime,
                   seed: int = 42) -> list[tuple[Category, dict]]:
    """Return (category, payload) pairs covering all six data types.

    `station` needs: id, kind, danger_level_m. Every cell gets elevation and drainage. About one
    cell in five gets no live reading (so it can never be scored above the no-live-data cap), and
    about one in seven has a rain reading that is already stale.
    """
    rng = random.Random(seed)
    cells = sorted(cells)
    out: list[tuple[Category, dict]] = []

    def env(source: str, cell: str, observed: datetime) -> dict:
        return {"source": source, "observed_at": observed.isoformat(), "h3_index": cell,
                "is_synthetic": True}

    for i, cell in enumerate(cells):
        tier_name = tier_for_distance(h3.grid_distance(cell, station_cell))
        tier = TIERS[tier_name]
        calm = tier_name in ("moderate", "light")

        out.append((Category.ELEVATION, {
            **env(SRC_DEM, cell, now - timedelta(days=30)),
            "elevation_m": _u(rng, tier.elevation, 2), "elevation_source": "demo-dem-v1"}))
        out.append((Category.DRAINAGE, {
            **env(SRC_DRAIN, cell, now - timedelta(days=10)),
            "capacity_score": _u(rng, tier.capacity, 0),
            "condition": rng.choice(tier.conditions),
            "blocked": rng.random() < tier.blocked_chance}))

        no_live = calm and i % 5 == 4
        if not no_live:
            stale = calm and i % 7 == 3
            age = timedelta(hours=5) if stale else timedelta(minutes=rng.randint(3, 12))
            out.append((Category.RAINFALL, {
                **env(SRC_RAIN, cell, now - age),
                "intensity_mm_per_hr": _u(rng, tier.rain),
                "accumulated_mm": _u(rng, tier.accumulated)}))

        # Past floods: common near the river, occasional elsewhere.
        events = {"severe": 3, "heavy": 2, "moderate": 1, "light": 0}[tier_name]
        for _ in range(events):
            out.append((Category.HISTORICAL_FLOOD, {
                **env(SRC_HISTORY, cell, now - timedelta(days=rng.randint(200, 3000))),
                "flooded": True, "severity": rng.randint(3, 5) if not calm else rng.randint(1, 3),
                "description": "Synthetic past flood event"}))

        # Citizen reports: several near the gauge, plus one lone unverified report elsewhere.
        reports = {"severe": 3, "heavy": 1}.get(tier_name, 0)
        if tier_name == "moderate" and i % 6 == 0:
            reports = 1
        for r in range(reports):
            out.append((Category.COMPLAINT, {
                **env(SRC_COMPLAINTS, cell, now - timedelta(minutes=rng.randint(10, 240))),
                "category": rng.choice(
                    ["WATERLOGGING", "BLOCKED_DRAIN", "OVERFLOW", "ROAD_FLOODED"]),
                "verification_status": (
                    "VERIFIED" if (r == 0 and tier_name == "severe") else "UNVERIFIED"),
                "text": "Synthetic citizen report"}))

    out.append((Category.WATER_LEVEL, {
        **env(SRC_WATER, station_cell, now - timedelta(minutes=4)),
        "station_id": station["id"], "station_kind": station["kind"],
        "level_m": round(station["danger_level_m"] * 0.85, 2),
        "danger_level_m": station["danger_level_m"]}))
    return out
