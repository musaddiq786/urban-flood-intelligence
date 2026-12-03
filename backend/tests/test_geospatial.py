from pathlib import Path

import pytest

from app.geospatial.city import load_city_config
from app.geospatial.grid import GridMapper, OutsideCityError, cells_in_bbox, generate_cells

CITY = Path(__file__).resolve().parents[2] / "data" / "sample" / "mumbai_demo_city.json"


@pytest.fixture(scope="module")
def city():
    return load_city_config(CITY)


@pytest.fixture(scope="module")
def cells(city):
    return generate_cells(city.boundary_shape(), city.h3_resolution)


def test_demo_city_is_labelled_synthetic(city):
    assert city.is_synthetic and "SYNTHETIC" in city.disclaimer


def test_enough_cells_for_demo(cells):
    assert len(cells) >= 40


def test_generation_is_deterministic(city, cells):
    again = generate_cells(city.boundary_shape(), city.h3_resolution)
    assert [c.h3_index for c in again] == [c.h3_index for c in cells]


def test_higher_resolution_gives_more_cells(city, cells):
    finer = generate_cells(city.boundary_shape(), city.h3_resolution + 1)
    assert len(finer) > len(cells) * 3


def test_cell_polygon_contains_its_centroid(cells):
    from shapely.geometry import Point
    for c in cells[:10]:
        assert c.polygon.is_valid and c.polygon.contains(Point(c.centroid_lon, c.centroid_lat))


def test_point_maps_to_same_cell_every_time(city, cells):
    mapper = GridMapper(city.boundary_shape(), city.h3_resolution, {c.h3_index for c in cells})
    c = cells[len(cells) // 2]
    assert mapper.point_to_cell(c.centroid_lat, c.centroid_lon) == c.h3_index
    assert mapper.point_to_cell(c.centroid_lat, c.centroid_lon) == c.h3_index


def test_point_in_sea_is_rejected(city, cells):
    mapper = GridMapper(city.boundary_shape(), city.h3_resolution, {c.h3_index for c in cells})
    with pytest.raises(OutsideCityError):
        mapper.point_to_cell(19.0, 72.5)  # Arabian Sea, far west of the boundary


def test_lat_lon_swap_is_caught(city, cells):
    # (lon, lat) passed in the wrong order must not silently map somewhere.
    mapper = GridMapper(city.boundary_shape(), city.h3_resolution, {c.h3_index for c in cells})
    with pytest.raises(OutsideCityError):
        mapper.point_to_cell(72.87, 19.07)


def test_validate_cell_rejects_garbage_and_wrong_resolution(city, cells):
    mapper = GridMapper(city.boundary_shape(), city.h3_resolution, {c.h3_index for c in cells})
    with pytest.raises(ValueError):
        mapper.validate_cell("not-a-cell")
    with pytest.raises(ValueError):
        mapper.validate_cell("8928308280fffff")  # valid H3 but resolution 9 and not in city


def test_bbox_filter(cells):
    inside = cells_in_bbox(cells, 72.85, 19.04, 72.87, 19.07)
    assert 0 < len(inside) < len(cells)
