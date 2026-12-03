"""Turn raw inputs into factor scores on a 0-100 scale (higher = more flood risk).

Each function returns a FactorReading:
  score=None, status="MISSING"  -> no usable data (NEVER treated as zero risk)
  status="OK" or "STALE"        -> score is valid; STALE lowers confidence elsewhere
"""
from dataclasses import dataclass
from datetime import datetime

from app.risk_engine.config import FactorParams
from app.risk_engine.inputs import GridInputs


@dataclass
class FactorReading:
    name: str
    score: float | None
    status: str  # OK | STALE | MISSING
    raw: dict
    observed_at: datetime | None = None
    age_s: float | None = None
    freshness: float = 1.0  # 0..1, used by confidence
    note: str | None = None


def clip01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _missing(name: str, note: str) -> FactorReading:
    return FactorReading(name, None, "MISSING", {}, note=note, freshness=0.0)


def _age_and_freshness(name: str, observed_at: datetime | None, now: datetime,
                       p: FactorParams) -> tuple[float | None, float, str]:
    if observed_at is None:
        return None, 1.0, "OK"
    age = max(0.0, (now - observed_at).total_seconds())
    half_life = p.half_life_s.get(name)
    freshness = 1.0 if half_life is None else 0.5 ** (age / half_life)
    stale_after = p.stale_after_s.get(name)
    return age, freshness, "STALE" if stale_after is not None and age > stale_after else "OK"


def rainfall(i: GridInputs, now: datetime, p: FactorParams) -> FactorReading:
    r = i.rainfall
    if r is None:
        return _missing("rainfall", "no rainfall observation")
    s = (p.rain_intensity_share * clip01(r.intensity_mm_per_hr / p.rain_intensity_max_mm_hr)
         + (1 - p.rain_intensity_share) * clip01(r.accumulated_mm / p.rain_accum_max_mm))
    age, fresh, status = _age_and_freshness("rainfall", r.observed_at, now, p)
    return FactorReading("rainfall", 100 * s, status,
                         {"intensity_mm_per_hr": r.intensity_mm_per_hr,
                          "accumulated_mm": r.accumulated_mm}, r.observed_at, age, fresh)


def water_level(i: GridInputs, now: datetime, p: FactorParams) -> FactorReading:
    w = i.water
    if w is None:
        return _missing("water_level", "no water-level observation")
    if not w.danger_level_m or w.danger_level_m <= 0:
        return _missing("water_level", "danger level unknown for this station")
    base = w.danger_level_m * p.water_warn_fraction
    s = clip01((w.level_m - base) / (w.danger_level_m - base))
    age, fresh, status = _age_and_freshness("water_level", w.observed_at, now, p)
    return FactorReading("water_level", 100 * s, status,
                         {"level_m": w.level_m, "danger_level_m": w.danger_level_m},
                         w.observed_at, age, fresh)


def elevation(i: GridInputs, now: datetime, p: FactorParams) -> FactorReading:
    if i.elevation_m is None or i.elevation_range_m is None:
        return _missing("elevation", "no elevation data")
    lo, hi = i.elevation_range_m
    if hi <= lo:
        return _missing("elevation", "city elevation range is degenerate")
    s = 1 - clip01((i.elevation_m - lo) / (hi - lo))  # lower ground = more vulnerable
    return FactorReading("elevation", 100 * s, "OK",
                         {"elevation_m": i.elevation_m, "city_min_m": lo, "city_max_m": hi})


def drainage(i: GridInputs, now: datetime, p: FactorParams) -> FactorReading:
    d = i.drainage
    if d is None:
        return _missing("drainage", "no drainage observation")
    if d.condition not in p.drainage_condition_penalty:
        return _missing("drainage", f"unknown drainage condition '{d.condition}'")
    capacity_gap = 100 - max(0.0, min(100.0, d.capacity_score))
    s = 0.5 * capacity_gap + 0.5 * p.drainage_condition_penalty[d.condition]
    if d.blocked:
        s += p.drainage_blocked_penalty
    age, fresh, status = _age_and_freshness("drainage", d.observed_at, now, p)
    return FactorReading("drainage", 100 * clip01(s / 100), status,
                         {"capacity_score": d.capacity_score, "condition": d.condition,
                          "blocked": d.blocked}, d.observed_at, age, fresh)


def historical(i: GridInputs, now: datetime, p: FactorParams) -> FactorReading:
    if i.history is None:
        return _missing("historical", "no historical flood record available")
    total = 0.0
    used = 0
    for e in i.history:
        years = (now - e.observed_at).total_seconds() / (365.25 * 86400)
        if not e.flooded or years < 0 or years > p.history_years:
            continue
        total += (e.severity / 5) * 0.5 ** (years / p.history_half_life_years)  # recent counts more
        used += 1
    return FactorReading("historical", 100 * clip01(total / p.history_saturation), "OK",
                         {"events_considered": used, "decayed_severity_sum": round(total, 3)})


def complaints(i: GridInputs, now: datetime, p: FactorParams) -> FactorReading:
    if i.complaints is None:
        return _missing("complaints", "no complaint data")
    window = p.complaint_window_hours * 3600
    recent = [c for c in i.complaints if 0 <= (now - c.observed_at).total_seconds() <= window]
    verified = sum(1 for c in recent if c.verification_status == "VERIFIED")
    unverified = sum(1 for c in recent if c.verification_status == "UNVERIFIED")
    # Unverified reports count for less and are capped: they are never "confirmed flooding".
    units = verified + min(unverified * p.unverified_weight, p.unverified_cap_units)
    newest = max((c.observed_at for c in recent), default=None)
    age, fresh, status = _age_and_freshness("complaints", newest, now, p)
    if newest is None:  # no recent complaints is a valid, fully fresh reading of "none"
        age, fresh, status = None, 1.0, "OK"
    return FactorReading("complaints", 100 * clip01(units / p.complaint_saturation), status,
                         {"verified": verified, "unverified": unverified}, newest, age, fresh)


ALL_FACTORS = [("rainfall", rainfall), ("water_level", water_level), ("elevation", elevation),
               ("drainage", drainage), ("historical", historical), ("complaints", complaints)]


