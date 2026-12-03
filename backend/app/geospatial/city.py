"""City configuration loaded from a JSON file.

To support another city, add a new JSON file with the same shape and point
CITY_CONFIG_PATH at it. No code changes are needed.
"""
import json
from pathlib import Path

from pydantic import BaseModel, Field, field_validator
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry


class WaterStation(BaseModel):
    id: str
    kind: str = Field(pattern="^(RIVER|TIDE)$")
    name: str
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    danger_level_m: float


class CityConfig(BaseModel):
    slug: str
    name: str
    timezone: str = "Asia/Kolkata"
    h3_resolution: int = Field(ge=4, le=11)
    is_synthetic: bool = False
    disclaimer: str | None = None
    boundary: dict  # GeoJSON Polygon or MultiPolygon, coordinates in [lon, lat]
    water_stations: list[WaterStation] = []

    @field_validator("boundary")
    @classmethod
    def _valid_boundary(cls, v: dict) -> dict:
        geom = shape(v)
        if geom.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError("boundary must be a Polygon or MultiPolygon")
        if not geom.is_valid or geom.is_empty:
            raise ValueError("boundary geometry is invalid or empty")
        return v

    def boundary_shape(self) -> BaseGeometry:
        return shape(self.boundary)


def load_city_config(path: str | Path) -> CityConfig:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"City config not found: {p}")
    return CityConfig.model_validate(json.loads(p.read_text(encoding="utf-8")))
