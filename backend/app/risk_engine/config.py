"""Risk model configuration: weights, thresholds and per-factor parameters.

Parameters here are BASELINE values chosen for a transparent demo. They are not
calibrated against real flood data. Operators can change them through the API.
"""
from pydantic import BaseModel, Field, model_validator

FACTORS = ["rainfall", "water_level", "elevation", "drainage", "historical", "complaints"]

DEFAULT_WEIGHTS = {"rainfall": 30.0, "water_level": 20.0, "elevation": 15.0,
                   "drainage": 15.0, "historical": 15.0, "complaints": 5.0}

CATEGORIES = ["LOW", "MODERATE", "HIGH", "CRITICAL"]


def validate_weights_sum(weights: dict[str, float], tolerance: float = 0.01) -> None:
    """Strict check used by the API: all six factors present, >= 0, total exactly 100."""
    missing = [f for f in FACTORS if f not in weights]
    extra = [k for k in weights if k not in FACTORS]
    if missing or extra:
        raise ValueError(f"weights must contain exactly {FACTORS}; missing={missing} extra={extra}")
    if any(w < 0 for w in weights.values()):
        raise ValueError("weights must not be negative")
    total = sum(weights.values())
    if abs(total - 100.0) > tolerance:
        raise ValueError(f"weights must total 100, got {total:g}")


def normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    """Scale any positive weights so they total 100 (used inside the engine)."""
    total = sum(max(0.0, weights.get(f, 0.0)) for f in FACTORS)
    if total <= 0:
        raise ValueError("at least one weight must be greater than zero")
    return {f: max(0.0, weights.get(f, 0.0)) * 100.0 / total for f in FACTORS}


class FactorParams(BaseModel):
    # Rainfall
    rain_intensity_max_mm_hr: float = Field(50, gt=0)  # intensity treated as "100"
    rain_accum_max_mm: float = Field(200, gt=0)        # accumulation treated as "100"
    rain_intensity_share: float = Field(0.6, ge=0, le=1)
    # Water level: score 0 at warn_fraction*danger, 100 at danger level
    water_warn_fraction: float = Field(0.5, ge=0, lt=1)
    # Water-level readings come from a station in one cell; they apply to cells within this
    # many H3 rings of it (nearest station wins).
    water_influence_rings: int = Field(2, ge=0, le=10)
    # Drainage
    drainage_condition_penalty: dict[str, float] = {"GOOD": 0, "FAIR": 25, "POOR": 60, "FAILED": 90}
    drainage_blocked_penalty: float = Field(25, ge=0, le=100)
    # Historical floods
    history_years: float = Field(10, gt=0)
    history_half_life_years: float = Field(5, gt=0)
    history_saturation: float = Field(3.0, gt=0)  # decayed-severity sum that equals score 100
    # Complaints
    complaint_window_hours: float = Field(24, gt=0)
    complaint_saturation: float = Field(5.0, gt=0)
    unverified_weight: float = Field(0.25, ge=0, le=1)
    unverified_cap_units: float = Field(1.0, ge=0)  # unverified complaints can add at most this
    # Freshness: half-life of confidence per factor (seconds); None = never decays
    half_life_s: dict[str, float | None] = {
        "rainfall": 3600, "water_level": 7200, "drainage": 30 * 86400,
        "elevation": None, "historical": None, "complaints": 6 * 3600}
    # Data older than this is flagged STALE (seconds); None = never stale
    stale_after_s: dict[str, float | None] = {
        "rainfall": 3 * 3600, "water_level": 6 * 3600, "drainage": 90 * 86400,
        "elevation": None, "historical": None, "complaints": 24 * 3600}
    # Without any live reading (rainfall or water level) the score cannot exceed this.
    no_live_data_cap: float = Field(49, ge=0, le=100)
    # A score built from fewer than this many data types is capped at the same value, because
    # re-scaling the weights would otherwise let one reading carry 100% of the score.
    # Set to 1 to switch the guard off.
    min_factors_for_full_score: int = Field(2, ge=1, le=6)
    # A low-confidence score may still open an alert when current rainfall AND water level both
    # have fresh readings (within one freshness half-life, not stale) that each reach the alert
    # level on their own. Set to False to let low confidence always block new alerts.
    corroborated_live_alerts: bool = True


class Thresholds(BaseModel):
    """Upper bounds (inclusive, whole numbers) of LOW, MODERATE and HIGH."""
    low_max: float = 24
    moderate_max: float = 49
    high_max: float = 74
    alert_min_category: str = "HIGH"
    alert_delta: float = Field(15, ge=0)
    low_confidence_threshold: float = Field(50, ge=0, le=100)

    @model_validator(mode="after")
    def _check(self):
        if not (0 <= self.low_max < self.moderate_max < self.high_max < 100):
            raise ValueError("thresholds must satisfy 0 <= low < moderate < high < 100")
        if self.alert_min_category not in CATEGORIES:
            raise ValueError(f"alert_min_category must be one of {CATEGORIES}")
        return self

    def alert_min_score(self) -> float:
        """Lowest score that falls in `alert_min_category` (the 'alert level' as a number)."""
        return {"LOW": 0.0, "MODERATE": self.low_max + 1, "HIGH": self.moderate_max + 1,
                "CRITICAL": self.high_max + 1}[self.alert_min_category]

    def categorize(self, score: float) -> str:
        # Bounds are inclusive whole numbers: 24.9 is still LOW, 25.0 is MODERATE.
        if score < self.low_max + 1:
            return "LOW"
        if score < self.moderate_max + 1:
            return "MODERATE"
        if score < self.high_max + 1:
            return "HIGH"
        return "CRITICAL"


class RiskConfig(BaseModel):
    version: int = 1
    weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    params: FactorParams = Field(default_factory=FactorParams)

    @model_validator(mode="after")
    def _weights_ok(self):
        validate_weights_sum(self.weights)
        return self
