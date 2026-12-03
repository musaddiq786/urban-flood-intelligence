"""Pure H3 grid helpers (no database). Easy to unit test.

Coordinate order warning: GeoJSON/Shapely use (lon, lat); H3 functions use (lat, lon).
"""
from dataclasses import dataclass

import h3
from shapely.geometry import Point, Polygon, mapping
from shapely.geometry.base import BaseGeometry


class OutsideCityError(ValueError):
    """The point is not inside the configured city boundary."""


@dataclass(frozen=True)
class CellGeometry:
    h3_index: str
    centroid_lat: float
    centroid_lon: float
    polygon: Polygon


def cell_geometry(h3_index: str) -> CellGeometry:
    lat, lon = h3.cell_to_latlng(h3_index)
    ring = [(lng, la) for la, lng in h3.cell_to_boundary(h3_index)]  # swap to (lon, lat)
    return CellGeometry(h3_index, lat, lon, Polygon(ring))


def generate_cells(boundary: BaseGeometry, resolution: int) -> list[CellGeometry]:
    """All H3 cells whose centre lies inside the boundary, sorted for determinism."""
    cells = h3.geo_to_cells(mapping(boundary), resolution)
    return [cell_geometry(c) for c in sorted(cells)]


class GridMapper:
    """Maps coordinates to the H3 cell that contains them, within a known cell set."""

    def __init__(self, boundary: BaseGeometry, resolution: int, known_cells: set[str]):
        self.boundary = boundary
        self.resolution = resolution
        self.known_cells = known_cells

    def point_to_cell(self, lat: float, lon: float) -> str:
        if not self.boundary.covers(Point(lon, lat)):
            raise OutsideCityError(f"({lat}, {lon}) is outside the configured city boundary")
        cell = h3.latlng_to_cell(lat, lon, self.resolution)
        if cell not in self.known_cells:
            # Point is inside the boundary but its cell centre was outside (edge cell).
            raise OutsideCityError(f"({lat}, {lon}) falls in a cell that is not monitored")
        return cell

    def validate_cell(self, h3_index: str) -> str:
        if not h3.is_valid_cell(h3_index) or h3.get_resolution(h3_index) != self.resolution:
            raise ValueError(f"'{h3_index}' is not a valid H3 cell at resolution {self.resolution}")
        if h3_index not in self.known_cells:
            raise OutsideCityError(f"cell {h3_index} is not part of the monitored city grid")
        return h3_index


def cells_in_bbox(cells: list[CellGeometry], min_lon: float, min_lat: float,
                  max_lon: float, max_lat: float) -> list[CellGeometry]:
    return [c for c in cells
            if min_lon <= c.centroid_lon <= max_lon and min_lat <= c.centroid_lat <= max_lat]
