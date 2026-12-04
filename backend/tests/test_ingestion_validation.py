from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.geospatial.city import load_city_config
from app.geospatial.grid import GridMapper, generate_cells
from app.ingestion.csv_import import CsvFormatError, parse_csv
from app.ingestion.payloads import Category
from app.ingestion.providers import MockRainfallProvider
from app.ingestion.validation import NormalizedObservation, Rejection, validate_observation

CITY = Path(__file__).resolve().parents[2] / "data" / "sample" / "mumbai_demo_city.json"
NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def mapper():
    city = load_city_config(CITY)
    cells = generate_cells(city.boundary_shape(), city.h3_resolution)
    return GridMapper(city.boundary_shape(), city.h3_resolution, {c.h3_index for c in cells})


def rain(**over):
    base = {"source": "t", "observed_at": "2026-07-01T11:30:00+00:00", "lat": 19.07,
            "lon": 72.875, "intensity_mm_per_hr": 12.0, "accumulated_mm": 30.0}
    base.update(over)
    return base


def test_valid_rainfall_is_normalized(mapper):
    r = validate_observation(Category.RAINFALL, rain(), mapper, NOW)
    assert isinstance(r, NormalizedObservation)
    assert r.values == {"intensity_mm_per_hr": 12.0, "accumulated_mm": 30.0,
                        "accumulation_window_hours": 24}
    assert len(r.h3_index) == 15


@pytest.mark.parametrize("override,field", [
    ({"intensity_mm_per_hr": -1}, "intensity_mm_per_hr"),
    ({"intensity_mm_per_hr": 9999}, "intensity_mm_per_hr"),
    ({"observed_at": "2026-07-01T11:30:00"}, "observed_at"),  # no timezone
    ({"source": ""}, "source"),
    ({"accumulated_mm": "abc"}, "accumulated_mm"),
])
def test_invalid_rainfall_is_rejected_with_field(mapper, override, field):
    r = validate_observation(Category.RAINFALL, rain(**override), mapper, NOW)
    assert isinstance(r, Rejection)
    assert any(field in x["field"] for x in r.reasons)


def test_future_timestamp_rejected(mapper):
    r = validate_observation(Category.RAINFALL,
                             rain(observed_at=(NOW + timedelta(hours=2)).isoformat()), mapper, NOW)
    assert isinstance(r, Rejection) and "future" in r.reasons[0]["message"]


def test_small_clock_skew_is_tolerated(mapper):
    r = validate_observation(
        Category.RAINFALL, rain(observed_at=(NOW + timedelta(minutes=2)).isoformat()), mapper, NOW)
    assert isinstance(r, NormalizedObservation)


def test_location_outside_city_rejected(mapper):
    r = validate_observation(Category.RAINFALL, rain(lat=19.0, lon=72.5), mapper, NOW)
    assert isinstance(r, Rejection) and r.reasons[0]["field"] == "location"


def test_missing_location_rejected(mapper):
    raw = rain()
    del raw["lat"], raw["lon"]
    assert isinstance(validate_observation(Category.RAINFALL, raw, mapper, NOW), Rejection)


def test_both_h3_and_latlon_rejected(mapper):
    r = validate_observation(Category.RAINFALL, rain(h3_index="88608a1a3dfffff"), mapper, NOW)
    assert isinstance(r, Rejection)


def test_unknown_field_rejected(mapper):
    r = validate_observation(Category.RAINFALL, rain(bogus=1), mapper, NOW)
    assert isinstance(r, Rejection)


def test_same_record_gives_same_idempotency_key(mapper):
    a = validate_observation(Category.RAINFALL, rain(), mapper, NOW)
    b = validate_observation(Category.RAINFALL, rain(), mapper, NOW)
    assert a.idempotency_key == b.idempotency_key


def test_different_value_gives_different_key(mapper):
    a = validate_observation(Category.RAINFALL, rain(), mapper, NOW)
    b = validate_observation(Category.RAINFALL, rain(intensity_mm_per_hr=13.0), mapper, NOW)
    assert a.idempotency_key != b.idempotency_key


def test_client_idempotency_key_is_used_and_scoped_to_source(mapper):
    a = validate_observation(Category.RAINFALL, rain(idempotency_key="k1"), mapper, NOW)
    b = validate_observation(Category.RAINFALL, rain(idempotency_key="k1", source="other"),
                             mapper, NOW)
    assert a.idempotency_key == "RAINFALL:t:k1" and a.idempotency_key != b.idempotency_key


def test_complaint_defaults_to_unverified(mapper):
    raw = {"source": "t", "observed_at": "2026-07-01T11:30:00+00:00", "lat": 19.07,
           "lon": 72.875, "category": "WATERLOGGING"}
    r = validate_observation(Category.COMPLAINT, raw, mapper, NOW)
    assert r.values["verification_status"] == "UNVERIFIED"


def test_drainage_condition_enum(mapper):
    raw = {"source": "t", "observed_at": "2026-07-01T11:30:00+00:00", "lat": 19.07,
           "lon": 72.875, "capacity_score": 50, "condition": "AWESOME"}
    assert isinstance(validate_observation(Category.DRAINAGE, raw, mapper, NOW), Rejection)


# ---- CSV ----
CSV = (
    "category,source,observed_at,lat,lon,intensity_mm_per_hr,accumulated_mm\n"
    "RAINFALL,t,2026-07-01T11:30:00+00:00,19.07,72.875,12,30\n"
    "rainfall,t,2026-07-01T11:31:00+00:00,19.07,72.875,13,31\n"
    "MARSHMALLOW,t,2026-07-01T11:30:00+00:00,19.07,72.875,,\n"
    "RAINFALL,t,2026-07-01T11:30:00+00:00,19.07,72.875,-5,30\n"
)


def test_csv_rows_and_numbers():
    rows = parse_csv(CSV)
    assert [r.row_number for r in rows] == [2, 3, 4, 5]
    assert rows[1].category == Category.RAINFALL  # case-insensitive
    assert rows[2].error and "MARSHMALLOW" in rows[2].error
    assert "intensity_mm_per_hr" in rows[0].raw


def test_csv_good_and_bad_rows_validated_separately(mapper):
    results = [validate_observation(r.category, r.raw, mapper, NOW)
               for r in parse_csv(CSV) if r.category]
    assert [type(x).__name__ for x in results] == [
        "NormalizedObservation", "NormalizedObservation", "Rejection"]


def test_csv_without_category_column_is_a_file_error():
    with pytest.raises(CsvFormatError):
        parse_csv("a,b\n1,2\n")


def test_csv_handles_utf8_bom():
    assert parse_csv(("\ufeff" + CSV).encode("utf-8"))[0].category == Category.RAINFALL


# ---- Mock provider ----
async def test_mock_provider_is_labelled_synthetic_and_deterministic(mapper):
    cells = sorted(mapper.known_cells)[:3]
    a = await MockRainfallProvider(cells, seed=1).fetch(NOW)
    b = await MockRainfallProvider(cells, seed=1).fetch(NOW)
    assert [r.payload for r in a] == [r.payload for r in b]
    assert all(r.payload["is_synthetic"] for r in a)
    assert "SIMULATED" in MockRainfallProvider.name
    for r in a:  # provider output must pass the real validator
        assert isinstance(validate_observation(r.category, r.payload, mapper, NOW),
                          NormalizedObservation)


def test_csv_complaint_kind_goes_in_complaint_category_column(mapper):
    """The `category` column names the data type, so a complaint's own kind needs its own column."""
    csv = ("category,source,observed_at,lat,lon,complaint_category,verification_status\n"
           "COMPLAINT,citizens,2026-07-01T11:00:00+00:00,19.07,72.875,waterlogging,VERIFIED\n"
           "COMPLAINT,citizens,2026-07-01T11:05:00+00:00,19.07,72.875,,\n")
    good, missing_kind = parse_csv(csv)
    assert good.category is Category.COMPLAINT and good.raw["category"] == "WATERLOGGING"
    out = validate_observation(good.category, good.raw, mapper, NOW)
    assert not isinstance(out, Rejection) and out.values["category"] == "WATERLOGGING"
    rejected = validate_observation(missing_kind.category, missing_kind.raw, mapper, NOW)
    assert isinstance(rejected, Rejection)
    assert any(r["field"] == "category" for r in rejected.reasons)
