from datetime import UTC, datetime, timedelta

import pytest

from app.risk_engine.config import (
    DEFAULT_WEIGHTS,
    RiskConfig,
    Thresholds,
    normalize_weights,
    validate_weights_sum,
)
from app.risk_engine.inputs import (
    ComplaintInput,
    DrainageInput,
    GridInputs,
    HistoryEvent,
    RainInput,
    WaterInput,
)
from app.risk_engine.model import WeightedBaselineModel

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
MODEL = WeightedBaselineModel()
TH = Thresholds()
CFG = RiskConfig()
ELEV_RANGE = (0.0, 20.0)


def fresh(minutes=5):
    return NOW - timedelta(minutes=minutes)


def inputs(rain=(10, 30), water=(2.0, 4.0), elev=10.0, drain=(70, "GOOD", False),
           history=(), complaints=()) -> GridInputs:
    """Builds a complete input set. Pass None for a part to make it missing."""
    return GridInputs(
        grid_id=1,
        rainfall=None if rain is None else RainInput(rain[0], rain[1], fresh()),
        water=None if water is None else WaterInput(water[0], water[1], fresh()),
        elevation_m=elev, elevation_range_m=ELEV_RANGE if elev is not None else None,
        drainage=None if drain is None else DrainageInput(drain[0], drain[1], drain[2], fresh()),
        history=None if history is None else [HistoryEvent(*h) for h in history],
        complaints=None if complaints is None else [ComplaintInput(*c) for c in complaints],
    )


def run(i, cfg=CFG, th=TH):
    return MODEL.score(i, cfg, th, NOW)


# ---------- configuration ----------
def test_default_weights_total_100():
    assert sum(DEFAULT_WEIGHTS.values()) == 100
    assert DEFAULT_WEIGHTS == {"rainfall": 30, "water_level": 20, "elevation": 15,
                               "drainage": 15, "historical": 15, "complaints": 5}


def test_normalize_weights_scales_to_100():
    w = normalize_weights({"rainfall": 3, "water_level": 2, "elevation": 1.5, "drainage": 1.5,
                           "historical": 1.5, "complaints": 0.5})
    assert sum(w.values()) == pytest.approx(100) and w["rainfall"] == pytest.approx(30)


def test_normalize_rejects_all_zero():
    with pytest.raises(ValueError):
        normalize_weights({f: 0 for f in DEFAULT_WEIGHTS})


@pytest.mark.parametrize("bad", [
    {**DEFAULT_WEIGHTS, "rainfall": 40},            # total 110
    {**DEFAULT_WEIGHTS, "rainfall": -5, "water_level": 55},  # negative
    {k: v for k, v in DEFAULT_WEIGHTS.items() if k != "complaints"},  # missing key
    {**DEFAULT_WEIGHTS, "magic": 0},                # unknown key
])
def test_strict_weight_validation_rejects(bad):
    with pytest.raises(ValueError):
        validate_weights_sum(bad)


@pytest.mark.parametrize("kwargs", [
    {"low_max": 50, "moderate_max": 40}, {"low_max": -1}, {"high_max": 100},
    {"alert_min_category": "SEVERE"},
])
def test_threshold_validation(kwargs):
    with pytest.raises(ValueError):
        Thresholds(**kwargs)


@pytest.mark.parametrize("score,cat", [(0, "LOW"), (24, "LOW"), (24.9, "LOW"), (25, "MODERATE"),
                                       (49.9, "MODERATE"), (50, "HIGH"), (74.9, "HIGH"),
                                       (75, "CRITICAL"), (100, "CRITICAL")])
def test_default_categories(score, cat):
    assert TH.categorize(score) == cat


def test_custom_thresholds_change_category():
    th = Thresholds(low_max=10, moderate_max=20, high_max=30)
    assert th.categorize(35) == "CRITICAL" and TH.categorize(35) == "MODERATE"


# ---------- the 10 engineering rules ----------
def test_rule1_lower_elevation_increases_risk():
    assert run(inputs(elev=1)).score > run(inputs(elev=19)).score


def test_rule2_worse_drainage_increases_risk():
    good = run(inputs(drain=(90, "GOOD", False))).score
    poor = run(inputs(drain=(30, "POOR", False))).score
    blocked = run(inputs(drain=(30, "POOR", True))).score
    assert good < poor < blocked


def test_rule3_more_rain_increases_risk():
    assert run(inputs(rain=(5, 10))).score < run(inputs(rain=(30, 100))).score \
        < run(inputs(rain=(60, 250))).score


def test_rule4_higher_water_increases_risk():
    assert run(inputs(water=(1.0, 4.0))).score < run(inputs(water=(3.5, 4.0))).score


def test_rule5_history_matters_but_cannot_dominate():
    quiet = run(inputs(history=()))
    flooded = run(inputs(history=[(NOW - timedelta(days=365 * y), 5, True) for y in (1, 2, 3, 4)]))
    assert flooded.score > quiet.score
    # With every factor present, the 15% history weight limits its contribution to <= 15 points.
    assert next(f for f in flooded.factors if f["factor"] == "historical")["contribution"] <= 15
    # And with calm current conditions it cannot push the grid to CRITICAL.
    calm = run(inputs(rain=(0, 0), water=(0.5, 4.0), elev=19, drain=(95, "GOOD", False),
                      history=[(NOW - timedelta(days=30 * y), 5, True) for y in range(1, 20)]))
    assert calm.category in ("LOW", "MODERATE")


def test_rule5_history_only_cannot_become_critical():
    i = GridInputs(grid_id=1, history=[HistoryEvent(NOW - timedelta(days=d), 5)
                                       for d in range(10, 400, 10)])
    r = run(i)
    assert r.score <= 49 and "NO_LIVE_DATA" in r.flags and r.low_confidence


def test_rule6_unverified_complaints_are_not_confirmed_flooding():
    def c(n, status):
        return [(fresh(), status)] * n
    verified = run(inputs(complaints=c(5, "VERIFIED"))).score
    unverified = run(inputs(complaints=c(50, "UNVERIFIED"))).score
    none = run(inputs(complaints=[])).score
    rejected = run(inputs(complaints=c(20, "REJECTED"))).score
    assert none < unverified < verified
    assert rejected == none
    # 50 unverified reports are capped far below 5 verified ones.
    assert (unverified - none) < (verified - none) / 2


def test_rule7_missing_data_is_not_zero_risk():
    full = run(inputs())
    no_drain = run(inputs(drain=None))
    assert "MISSING:drainage" in no_drain.flags
    row = next(f for f in no_drain.factors if f["factor"] == "drainage")
    assert row["status"] == "MISSING" and row["factor_score"] is None
    assert no_drain.confidence < full.confidence
    # Poor drainage + missing everywhere else must not look safer than "unknown".
    worst_case = run(inputs(drain=(5, "FAILED", True)))
    assert no_drain.score is not None and worst_case.score > no_drain.score


def test_rule7_remaining_weights_are_rescaled():
    r = run(inputs(drain=None, history=None, complaints=None))
    assert sum(f["weight_effective"] for f in r.factors) == pytest.approx(100, abs=0.1)
    assert next(f for f in r.factors if f["factor"] == "drainage")["weight_effective"] == 0


def test_rule8_stale_data_lowers_confidence():
    old = inputs()
    old.rainfall.observed_at = NOW - timedelta(hours=10)
    old.water.observed_at = NOW - timedelta(hours=20)
    a, b = run(inputs()), run(old)
    assert b.confidence < a.confidence
    assert "STALE:rainfall" in b.flags and "STALE:water_level" in b.flags


def test_rule9_scores_are_bounded():
    worst = run(inputs(rain=(500, 2000), water=(40, 4), elev=-50, drain=(0, "FAILED", True),
                       history=[(NOW - timedelta(days=d), 5) for d in range(1, 300, 5)],
                       complaints=[(fresh(), "VERIFIED")] * 99))
    best = run(inputs(rain=(0, 0), water=(0, 4), elev=20, drain=(100, "GOOD", False)))
    assert 0 <= best.score <= worst.score <= 100
    assert worst.category == "CRITICAL" and best.category == "LOW"


def test_rule10_low_confidence_is_flagged_and_explained():
    r = run(inputs(rain=None, water=None, drain=None, history=None, complaints=None))
    assert r.low_confidence and "LOW_CONFIDENCE" in r.flags
    assert "LOW CONFIDENCE" in r.explanation["en"]
    assert "कमी विश्वासार्हता" in r.explanation["mr"]


def test_threshold_for_low_confidence_is_configurable():
    strict = Thresholds(low_confidence_threshold=99)
    assert run(inputs(), th=strict).low_confidence
    assert not run(inputs(), th=Thresholds(low_confidence_threshold=10)).low_confidence


# ---------- confidence, no data, explanations ----------
def test_full_fresh_data_gives_high_confidence():
    r = run(inputs())
    assert r.confidence > 90 and not r.low_confidence


def test_no_data_at_all_is_not_low_risk():
    r = run(GridInputs(grid_id=9))
    assert r.score is None and r.category == "NO_DATA" and r.confidence == 0
    assert r.low_confidence and "NO_DATA" in r.flags


def test_contributions_add_up_to_score():
    r = run(inputs(history=[(NOW - timedelta(days=400), 3)], complaints=[(fresh(), "VERIFIED")]))
    assert sum(f["contribution"] for f in r.factors) == pytest.approx(r.score, abs=0.2)


def test_changing_weights_changes_score():
    base = run(inputs(rain=(50, 200), elev=19))
    heavy_rain = RiskConfig(weights={**DEFAULT_WEIGHTS, "rainfall": 60, "elevation": 0,
                                     "water_level": 10, "drainage": 15, "historical": 10,
                                     "complaints": 5})
    assert run(inputs(rain=(50, 200), elev=19), cfg=heavy_rain).score > base.score


def test_zero_weight_factor_is_ignored():
    cfg = RiskConfig(weights={**DEFAULT_WEIGHTS, "rainfall": 0, "elevation": 45})
    r = run(inputs(), cfg=cfg)
    row = next(f for f in r.factors if f["factor"] == "rainfall")
    assert row["weight_effective"] == 0 and row["contribution"] == 0


def test_explanations_exist_in_both_languages_and_state_disclaimer():
    r = run(inputs(drain=None))
    assert "Risk score" in r.explanation["en"] and "Not an official warning" in r.explanation["en"]
    assert "जोखीम गुण" in r.explanation["mr"] and "अधिकृत इशारा नाही" in r.explanation["mr"]
    assert "drainage" in r.explanation["en"] and "निचरा" in r.explanation["mr"]


def test_snapshot_is_json_serialisable_and_reproducible():
    import json
    r = run(inputs())
    json.dumps(r.inputs_snapshot)
    assert r.inputs_snapshot["rainfall"]["intensity_mm_per_hr"] == 10


def test_deterministic():
    a, b = run(inputs()), run(inputs())
    assert (a.score, a.confidence, a.factors) == (b.score, b.confidence, b.factors)


def test_water_level_without_danger_level_is_missing_not_zero():
    r = run(inputs(water=(3.0, None)))
    row = next(f for f in r.factors if f["factor"] == "water_level")
    assert row["status"] == "MISSING"
