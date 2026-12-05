"""The risk model interface and the baseline weighted implementation.

DISCLAIMER: WeightedBaselineModel is a transparent, configurable formula. It is NOT a
scientifically validated flood prediction model.

FUTURE ML: implement the RiskModel protocol (same score() signature) and pass it to the
orchestrator instead of, or together with, the baseline model. Nothing else needs to change.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.risk_engine import factors as F
from app.risk_engine.config import FACTORS, RiskConfig, Thresholds, normalize_weights
from app.risk_engine.explain import build_explanation
from app.risk_engine.inputs import GridInputs

LIVE_FACTORS = ("rainfall", "water_level")  # current-condition measurements


@dataclass
class RiskResult:
    grid_id: int
    score: float | None          # None when NO_DATA
    category: str                # LOW | MODERATE | HIGH | CRITICAL | NO_DATA
    confidence: float            # 0..100
    low_confidence: bool
    calculated_at: datetime
    model_name: str
    model_version: str
    factors: list[dict]
    flags: list[str] = field(default_factory=list)
    explanation: dict = field(default_factory=dict)  # {"en": str, "mr": str}
    inputs_snapshot: dict = field(default_factory=dict)


class RiskModel(Protocol):
    name: str
    version: str

    def score(self, inputs: GridInputs, config: RiskConfig, thresholds: Thresholds,
              now: datetime) -> RiskResult: ...


class WeightedBaselineModel:
    name = "weighted-baseline"
    version = "1.0"

    def score(self, inputs: GridInputs, config: RiskConfig, thresholds: Thresholds,
              now: datetime) -> RiskResult:
        weights = normalize_weights(config.weights)
        readings = {name: fn(inputs, now, config.params) for name, fn in F.ALL_FACTORS}

        # A factor is usable only if it has a score AND a non-zero weight.
        usable = [n for n in FACTORS if readings[n].score is not None and weights[n] > 0]
        flags = [f"MISSING:{n}" for n in FACTORS if readings[n].status == "MISSING"]
        flags += [f"STALE:{n}" for n in FACTORS if readings[n].status == "STALE"]

        if not usable:
            return self._build(inputs, now, config, None, "NO_DATA", 0.0, True, readings,
                               weights, {}, ["NO_DATA", *flags])

        # Missing factors are dropped and the remaining weights re-scaled to total 100.
        w_usable = sum(weights[n] for n in usable)
        eff = {n: weights[n] * 100.0 / w_usable for n in usable}
        score = float(sum((readings[n].score or 0.0) * eff[n] / 100.0 for n in usable))

        # Past floods, terrain, drainage and complaints cannot make a grid CRITICAL without a
        # current rainfall / water-level reading.
        if not any(n in usable for n in LIVE_FACTORS):
            score = min(score, config.params.no_live_data_cap)
            flags.append("NO_LIVE_DATA")

        # One data type alone is not enough evidence for a High or Critical score, even though
        # re-scaling gives it 100% of the weight. Same cap as above; confidence is untouched.
        if len(usable) < config.params.min_factors_for_full_score:
            score = min(score, config.params.no_live_data_cap)
            flags.append("INSUFFICIENT_FACTORS")

        score = max(0.0, min(100.0, round(score, 1)))

        coverage = w_usable / sum(weights.values())
        freshness = sum(weights[n] * readings[n].freshness for n in usable) / w_usable
        confidence = round(100.0 * coverage * freshness, 1)
        low = confidence < thresholds.low_confidence_threshold
        if low:
            flags.append("LOW_CONFIDENCE")
            if self._live_corroborated(readings, usable, flags, config, thresholds):
                flags.append("LIVE_CORROBORATED")

        return self._build(inputs, now, config, score, thresholds.categorize(score), confidence,
                           low, readings, weights, eff, flags)

    @staticmethod
    def _live_corroborated(readings, usable, flags, config, thresholds) -> bool:
        """True when rainfall AND water level independently support an alert-level score.

        Both need a usable reading that is not stale, is within one freshness half-life
        (freshness >= 0.5) and whose own factor score reaches the alert level. A cell that the
        single-factor guard capped can never qualify.
        """
        if not config.params.corroborated_live_alerts or "INSUFFICIENT_FACTORS" in flags:
            return False
        need = thresholds.alert_min_score()
        for name in LIVE_FACTORS:
            r = readings[name]
            if (name not in usable or r.status != "OK" or r.freshness < 0.5
                    or r.score is None or r.score < need):
                return False
        return True

    def _build(self, inputs, now, config, score, category, confidence, low, readings, weights,
               eff, flags) -> RiskResult:
        rows = []
        for n in FACTORS:
            r = readings[n]
            contribution = r.score * eff.get(n, 0.0) / 100.0 if r.score is not None else 0.0
            rows.append({
                "factor": n, "status": r.status, "raw": r.raw,
                "factor_score": None if r.score is None else round(r.score, 1),
                "weight_configured": round(weights[n], 2),
                "weight_effective": round(eff.get(n, 0.0), 2),
                "contribution": round(contribution, 2),
                "age_seconds": None if r.age_s is None else round(r.age_s),
                "freshness": round(r.freshness, 3), "note": r.note,
            })
        res = RiskResult(inputs.grid_id, score, category, confidence, low, now, self.name,
                         self.version, rows, flags, {}, inputs.snapshot())
        res.explanation = build_explanation(res, config.params.no_live_data_cap)
        return res
