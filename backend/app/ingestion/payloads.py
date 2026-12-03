"""Input payload schemas, one per data category. These ARE the validation rules.

Every payload says where (h3_index OR lat+lon), when (observed_at, timezone-aware),
who (source) and what (category-specific fields).
"""
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Category(StrEnum):
    RAINFALL = "RAINFALL"
    WATER_LEVEL = "WATER_LEVEL"
    ELEVATION = "ELEVATION"
    DRAINAGE = "DRAINAGE"
    HISTORICAL_FLOOD = "HISTORICAL_FLOOD"
    COMPLAINT = "COMPLAINT"


class BasePayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: str = Field(min_length=1, max_length=64, description="Data source key")
    observed_at: datetime = Field(description="When it was measured. Must include a timezone.")
    h3_index: str | None = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    idempotency_key: str | None = Field(default=None, max_length=100)
    is_synthetic: bool = False

    @field_validator("observed_at")
    @classmethod
    def _needs_timezone(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("must include a timezone (e.g. 2026-07-01T10:00:00+05:30)")
        return v

    @model_validator(mode="after")
    def _check_location(self):
        has_point = self.lat is not None and self.lon is not None
        if not self.h3_index and not has_point:
            raise ValueError("provide either h3_index or both lat and lon")
        if self.h3_index and (self.lat is not None or self.lon is not None):
            raise ValueError("provide h3_index OR lat/lon, not both")
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat and lon must be given together")
        return self


class RainfallPayload(BasePayload):
    intensity_mm_per_hr: float = Field(ge=0, le=500)
    accumulated_mm: float = Field(ge=0, le=2000)
    accumulation_window_hours: int = Field(default=24, ge=1, le=168)


class WaterLevelPayload(BasePayload):
    station_id: str = Field(min_length=1, max_length=64)
    station_kind: Literal["RIVER", "TIDE"]
    level_m: float = Field(ge=-10, le=50)
    danger_level_m: float | None = Field(default=None, gt=0, le=50)


class ElevationPayload(BasePayload):
    elevation_m: float = Field(ge=-50, le=1000)
    elevation_source: str = Field(min_length=1, max_length=64)


class DrainagePayload(BasePayload):
    capacity_score: float = Field(ge=0, le=100, description="100 = full design capacity")
    condition: Literal["GOOD", "FAIR", "POOR", "FAILED"]
    blocked: bool = False


class HistoricalFloodPayload(BasePayload):
    flooded: bool = True
    severity: int = Field(ge=1, le=5)
    description: str | None = Field(default=None, max_length=1000)


class ComplaintPayload(BasePayload):
    category: Literal["WATERLOGGING", "BLOCKED_DRAIN", "OVERFLOW", "ROAD_FLOODED", "OTHER"]
    verification_status: Literal["UNVERIFIED", "VERIFIED", "REJECTED"] = "UNVERIFIED"
    text: str | None = Field(default=None, max_length=1000)


PAYLOAD_MODELS: dict[Category, type[BasePayload]] = {
    Category.RAINFALL: RainfallPayload,
    Category.WATER_LEVEL: WaterLevelPayload,
    Category.ELEVATION: ElevationPayload,
    Category.DRAINAGE: DrainagePayload,
    Category.HISTORICAL_FLOOD: HistoricalFloodPayload,
    Category.COMPLAINT: ComplaintPayload,
}

# Fields that belong to the common envelope, not to the category-specific value.
ENVELOPE_FIELDS = {"source", "observed_at", "h3_index", "lat", "lon", "idempotency_key",
                   "is_synthetic"}
