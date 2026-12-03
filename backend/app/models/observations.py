"""The six observation tables. All share the same envelope (ObservationMixin).

Common normalized fields: id, source, observed_at, grid, validation_status, freshness
(freshness is computed at read time from observed_at, so it never goes stale in the DB).
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.models.base import Base, utcnow


class ObservationMixin:
    id: Mapped[int] = mapped_column(primary_key=True)

    @declared_attr
    def grid_id(cls) -> Mapped[int]:
        return mapped_column(ForeignKey("grid_cells.id"), index=False)

    @declared_attr
    def source_id(cls) -> Mapped[int]:
        return mapped_column(ForeignKey("data_sources.id"))

    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(16), default="VALID")
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


class RainfallObservation(ObservationMixin, Base):
    __tablename__ = "rainfall_observations"
    intensity_mm_per_hr: Mapped[float] = mapped_column(Float)
    accumulated_mm: Mapped[float] = mapped_column(Float)
    accumulation_window_hours: Mapped[int] = mapped_column(Integer, default=24)
    __table_args__ = (Index("ix_rain_grid_time", "grid_id", "observed_at"),)


class WaterLevelObservation(ObservationMixin, Base):
    __tablename__ = "water_level_observations"
    station_id: Mapped[str] = mapped_column(String(64))
    station_kind: Mapped[str] = mapped_column(String(8))  # RIVER | TIDE
    level_m: Mapped[float] = mapped_column(Float)
    danger_level_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    __table_args__ = (Index("ix_water_grid_time", "grid_id", "observed_at"),)


class ElevationObservation(ObservationMixin, Base):
    __tablename__ = "elevation_observations"
    elevation_m: Mapped[float] = mapped_column(Float)
    elevation_source: Mapped[str] = mapped_column(String(64))
    __table_args__ = (Index("ix_elev_grid_time", "grid_id", "observed_at"),)


class DrainageObservation(ObservationMixin, Base):
    __tablename__ = "drainage_observations"
    capacity_score: Mapped[float] = mapped_column(Float)  # 0 (none) .. 100 (full design capacity)
    condition: Mapped[str] = mapped_column(String(8))  # GOOD | FAIR | POOR | FAILED
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ix_drain_grid_time", "grid_id", "observed_at"),)


class HistoricalFloodEvent(ObservationMixin, Base):
    __tablename__ = "historical_flood_events"
    flooded: Mapped[bool] = mapped_column(Boolean, default=True)
    severity: Mapped[int] = mapped_column(Integer)  # 1 minor .. 5 severe
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (Index("ix_hist_grid_time", "grid_id", "observed_at"),)


class CitizenComplaint(ObservationMixin, Base):
    __tablename__ = "citizen_complaints"
    category: Mapped[str] = mapped_column(String(32))  # WATERLOGGING, BLOCKED_DRAIN, ...
    verification_status: Mapped[str] = mapped_column(String(16), default="UNVERIFIED")
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (Index("ix_compl_grid_time", "grid_id", "observed_at"),)
