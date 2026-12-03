"""Database side of the grid: store city + cells, and build a GridContext for lookups."""
from dataclasses import dataclass

from geoalchemy2.elements import WKTElement
from shapely.geometry import MultiPolygon, Polygon
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.geospatial.city import CityConfig
from app.geospatial.grid import GridMapper, generate_cells
from app.models import CityConfiguration, GridCell


@dataclass
class GridContext:
    city_id: int
    mapper: GridMapper
    h3_to_id: dict[str, int]
    id_to_h3: dict[int, str]


def _wkt(geom) -> WKTElement:
    return WKTElement(geom.wkt, srid=4326)


async def sync_city_grid(session: AsyncSession, cfg: CityConfig) -> int:
    """Create/update the city and insert any missing cells. Safe to run repeatedly."""
    boundary = cfg.boundary_shape()
    if isinstance(boundary, Polygon):
        boundary = MultiPolygon([boundary])
    city = (await session.execute(
        select(CityConfiguration).where(CityConfiguration.slug == cfg.slug))).scalar_one_or_none()
    if city is None:
        city = CityConfiguration(slug=cfg.slug, name=cfg.name, h3_resolution=cfg.h3_resolution,
                                 timezone=cfg.timezone, is_synthetic=cfg.is_synthetic,
                                 boundary=_wkt(boundary))
        session.add(city)
        await session.flush()
    else:
        city.name, city.timezone, city.is_synthetic = cfg.name, cfg.timezone, cfg.is_synthetic

    existing = set((await session.execute(
        select(GridCell.h3_index).where(GridCell.city_id == city.id))).scalars())
    for c in generate_cells(cfg.boundary_shape(), cfg.h3_resolution):
        if c.h3_index not in existing:
            session.add(GridCell(h3_index=c.h3_index, city_id=city.id, resolution=cfg.h3_resolution,
                                 centroid=_wkt(_point(c)), geom=_wkt(c.polygon)))
    await session.flush()
    return city.id


def _point(c):
    from shapely.geometry import Point
    return Point(c.centroid_lon, c.centroid_lat)


async def load_grid_context(session: AsyncSession, cfg: CityConfig) -> GridContext:
    city = (await session.execute(
        select(CityConfiguration).where(CityConfiguration.slug == cfg.slug))).scalar_one()
    rows = (await session.execute(
        select(GridCell.id, GridCell.h3_index).where(GridCell.city_id == city.id))).all()
    h3_to_id = {h: i for i, h in rows}
    mapper = GridMapper(cfg.boundary_shape(), cfg.h3_resolution, set(h3_to_id))
    return GridContext(city.id, mapper, h3_to_id, {i: h for h, i in h3_to_id.items()})
