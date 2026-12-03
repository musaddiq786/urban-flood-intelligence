"""city_configurations, grid_cells, data_sources."""
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class CityConfiguration(Base, TimestampMixin):
    __tablename__ = "city_configurations"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    boundary = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True))
    h3_resolution: Mapped[int] = mapped_column(Integer)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


class GridCell(Base, TimestampMixin):
    __tablename__ = "grid_cells"
    id: Mapped[int] = mapped_column(primary_key=True)
    h3_index: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("city_configurations.id"), index=True)
    resolution: Mapped[int] = mapped_column(Integer)
    centroid = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))
    geom = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True))


class DataSource(Base, TimestampMixin):
    __tablename__ = "data_sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(32))  # RAINFALL, WATER_LEVEL, ...
    kind: Mapped[str] = mapped_column(String(16))  # REST | CSV | PROVIDER | MOCK
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_age_seconds: Mapped[int] = mapped_column(Integer, default=3600)  # freshness budget
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_record_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
