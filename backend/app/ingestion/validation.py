"""Turn a raw dict into a NormalizedObservation, or explain exactly why it was rejected.

Pure function: no database. The caller supplies the GridMapper and the current time.
"""
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import ValidationError

from app.geospatial.grid import GridMapper, OutsideCityError
from app.ingestion.payloads import ENVELOPE_FIELDS, PAYLOAD_MODELS, Category

FUTURE_TOLERANCE = timedelta(minutes=5)  # clock skew allowed between sensors and server


@dataclass(frozen=True)
class NormalizedObservation:
    category: Category
    source: str
    observed_at: datetime
    h3_index: str
    values: dict  # category-specific fields only
    idempotency_key: str
    is_synthetic: bool
    validation_status: str = "VALID"


@dataclass
class Rejection:
    reasons: list[dict] = field(default_factory=list)  # [{"field": ..., "message": ...}]

    def summary(self) -> str:
        return "; ".join(f"{r['field']}: {r['message']}" for r in self.reasons)[:500]


def compute_idempotency_key(category: Category, source: str, h3_index: str,
                            observed_at: datetime, values: dict, client_key: str | None) -> str:
    """Client-supplied key wins; otherwise hash the identifying content of the record."""
    if client_key:
        return f"{category.value}:{source}:{client_key}"
    blob = json.dumps([category.value, source, h3_index, observed_at.isoformat(), values],
                      sort_keys=True, default=str)
    return "h:" + hashlib.sha256(blob.encode()).hexdigest()


def validate_observation(category: Category, raw: dict, mapper: GridMapper,
                         now: datetime) -> NormalizedObservation | Rejection:
    try:
        payload = PAYLOAD_MODELS[category].model_validate(raw)
    except ValidationError as exc:
        return Rejection([{"field": ".".join(str(p) for p in e["loc"]) or "payload",
                           "message": e["msg"].removeprefix("Value error, ")}
                          for e in exc.errors()])

    if payload.observed_at > now + FUTURE_TOLERANCE:
        return Rejection([{"field": "observed_at", "message": "timestamp is in the future"}])

    try:
        if payload.h3_index:
            h3_index = mapper.validate_cell(payload.h3_index)
        else:
            h3_index = mapper.point_to_cell(payload.lat, payload.lon)  # type: ignore[arg-type]
    except (OutsideCityError, ValueError) as exc:
        return Rejection([{"field": "location", "message": str(exc)}])

    values = payload.model_dump(exclude=ENVELOPE_FIELDS)
    key = compute_idempotency_key(category, payload.source, h3_index, payload.observed_at,
                                  values, payload.idempotency_key)
    return NormalizedObservation(category, payload.source, payload.observed_at, h3_index,
                                 values, key, payload.is_synthetic)
