"""Inputs to the risk model for ONE grid cell. Plain data, no database objects."""
from dataclasses import asdict, dataclass, field
from datetime import datetime


@dataclass
class RainInput:
    intensity_mm_per_hr: float
    accumulated_mm: float
    observed_at: datetime


@dataclass
class WaterInput:
    level_m: float
    danger_level_m: float | None
    observed_at: datetime


@dataclass
class DrainageInput:
    capacity_score: float  # 0..100, 100 = full capacity
    condition: str         # GOOD | FAIR | POOR | FAILED
    blocked: bool
    observed_at: datetime


@dataclass
class HistoryEvent:
    observed_at: datetime
    severity: int  # 1..5
    flooded: bool = True


@dataclass
class ComplaintInput:
    observed_at: datetime
    verification_status: str  # UNVERIFIED | VERIFIED | REJECTED


@dataclass
class GridInputs:
    """None means "we have no data". An empty list means "we checked: none recorded"."""
    grid_id: int
    rainfall: RainInput | None = None
    water: WaterInput | None = None
    elevation_m: float | None = None
    # City-wide elevation range, used to turn an elevation into a relative vulnerability.
    elevation_range_m: tuple[float, float] | None = None
    drainage: DrainageInput | None = None
    history: list[HistoryEvent] | None = None
    complaints: list[ComplaintInput] | None = None
    # Time of the elevation / history record, only used for freshness reporting
    extra: dict = field(default_factory=dict)

    def snapshot(self) -> dict:
        """JSON-friendly copy stored with each score so it can be reproduced later."""
        def conv(v):
            if isinstance(v, datetime):
                return v.isoformat()
            if isinstance(v, dict):
                return {k: conv(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [conv(x) for x in v]
            return v
        return conv(asdict(self))
