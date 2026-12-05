"""Alert rules, lifecycle, history, and no-duplicate guarantees."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.alerts.rules import can_transition, is_condition_eased, should_alert
from app.alerts.service import add_note, evaluate_scores, get_history, transition
from app.core.errors import AppError
from app.models import Alert, RiskScore, User
from app.risk_engine.config import Thresholds
from app.risk_engine.orchestrator import load_active_config

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
TH = Thresholds()  # alert at HIGH (score >= 50), delta 15


# ---------------- pure rules ----------------
def test_category_threshold_triggers():
    assert should_alert(60, "HIGH", TH, None).code == "CATEGORY_THRESHOLD"
    assert should_alert(90, "CRITICAL", TH, None).code == "CATEGORY_THRESHOLD"


def test_below_threshold_without_history_does_not_trigger():
    assert should_alert(40, "MODERATE", TH, None) is None
    assert should_alert(5, "LOW", TH, None) is None


def test_no_data_never_triggers():
    assert should_alert(None, "NO_DATA", TH, None) is None


def test_alert_level_is_configurable():
    th = Thresholds(alert_min_category="CRITICAL")
    assert should_alert(60, "HIGH", th, None) is None
    assert should_alert(80, "CRITICAL", th, None) is not None
    th = Thresholds(alert_min_category="MODERATE")
    assert should_alert(30, "MODERATE", th, None) is not None


def test_rise_rule_uses_delta_from_last_alert():
    assert should_alert(40, "MODERATE", TH, 25).code == "SCORE_RISE"  # +15 exactly
    assert should_alert(39, "MODERATE", TH, 25) is None                # +14


def test_delta_is_configurable_and_zero_disables():
    assert should_alert(32, "MODERATE", Thresholds(alert_delta=5), 25) is not None
    assert should_alert(48, "MODERATE", Thresholds(alert_delta=0), 25) is None


def test_condition_eased_only_when_below_alert_level():
    assert is_condition_eased("MODERATE", TH)
    assert not is_condition_eased("HIGH", TH)
    assert not is_condition_eased("NO_DATA", TH)


def test_only_two_forward_transitions_are_legal():
    assert can_transition("ACTIVE", "ACKNOWLEDGED")
    assert can_transition("ACKNOWLEDGED", "RESOLVED")
    for a, b in [("ACTIVE", "RESOLVED"), ("ACKNOWLEDGED", "ACTIVE"), ("RESOLVED", "ACTIVE"),
                 ("RESOLVED", "ACKNOWLEDGED"), ("ACTIVE", "ACTIVE")]:
        assert not can_transition(a, b)


# ---------------- database ----------------
async def make_score(s, grid_id, score, category, at=NOW, low_confidence=False, flags=()):
    _, th, cid, tid = await load_active_config(s)
    row = RiskScore(grid_id=grid_id, score=score, category=category, confidence=80,
                    low_confidence=low_confidence, calculated_at=at, model_name="t",
                    model_version="1", config_id=cid, threshold_id=tid, factors=[],
                    explanation={"flags": list(flags)}, inputs_snapshot={}, is_synthetic=True)
    s.add(row)
    await s.flush()
    return row


async def open_count(s, grid_id):
    return (await s.execute(select(func.count()).select_from(Alert).where(
        Alert.grid_id == grid_id, Alert.status.in_(["ACTIVE", "ACKNOWLEDGED"])))).scalar_one()


async def test_alert_created_with_all_fields_and_history(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        # A low-confidence score only opens an alert when the risk model marked it as
        # corroborated by current rainfall AND water level (Phase 3B). This also checks that
        # the low-confidence marking is carried onto the alert.
        sc = await make_score(s, gid, 62, "HIGH", low_confidence=True,
                              flags=("LOW_CONFIDENCE", "LIVE_CORROBORATED"))
        created = await evaluate_scores(s, [sc], TH, NOW)
        await s.commit()
        assert len(created) == 1
        a = created[0]
        assert (a.grid_id, a.score, a.severity, a.status) == (gid, 62, "HIGH", "ACTIVE")
        assert a.confidence == 80 and a.low_confidence and a.is_synthetic
        assert a.risk_score_id == sc.id and a.trigger_reason and a.created_at == NOW
        hist = await get_history(s, a.id)
        assert [(h.from_status, h.to_status) for h in hist] == [(None, "ACTIVE")]
        assert "allowed despite low confidence" in a.trigger_reason


async def test_low_confidence_score_without_corroboration_opens_no_alert(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        sc = await make_score(s, gid, 95, "CRITICAL", low_confidence=True,
                              flags=("LOW_CONFIDENCE",))
        assert await evaluate_scores(s, [sc], TH, NOW) == []
        await s.commit()
        assert await open_count(s, gid) == 0


async def test_unchanged_or_worse_conditions_create_no_second_alert(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        first = await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW)
        again = await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW)
        worse = await evaluate_scores(s, [await make_score(s, gid, 95, "CRITICAL")], TH, NOW)
        await s.commit()
        assert len(first) == 1 and again == [] and worse == []
        assert await open_count(s, gid) == 1


async def test_acknowledged_alert_still_blocks_duplicates(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        a = (await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW))[0]
        await transition(s, a.id, "ACKNOWLEDGED", None, NOW)
        again = await evaluate_scores(s, [await make_score(s, gid, 70, "HIGH")], TH, NOW)
        await s.commit()
        assert again == [] and await open_count(s, gid) == 1


async def test_eased_flag_set_and_cleared_alert_stays_open(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        a = (await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW))[0]
        await evaluate_scores(s, [await make_score(s, gid, 20, "LOW")], TH, NOW)
        assert a.status == "ACTIVE" and a.condition_eased
        await evaluate_scores(s, [await make_score(s, gid, None, "NO_DATA")], TH, NOW)
        assert a.condition_eased  # no data says nothing
        await evaluate_scores(s, [await make_score(s, gid, 70, "HIGH")], TH, NOW)
        assert not a.condition_eased


async def test_new_alert_allowed_after_resolve(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        a = (await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW))[0]
        await transition(s, a.id, "ACKNOWLEDGED", None, NOW)
        await transition(s, a.id, "RESOLVED", None, NOW)
        b = await evaluate_scores(s, [await make_score(s, gid, 65, "HIGH")], TH, NOW)
        await s.commit()
        assert len(b) == 1 and b[0].id != a.id


async def test_rise_rule_against_last_alert_in_database(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    th = Thresholds(alert_min_category="CRITICAL")
    async with sessions() as s:
        a = (await evaluate_scores(s, [await make_score(s, gid, 80, "CRITICAL")], th, NOW))[0]
        await transition(s, a.id, "ACKNOWLEDGED", None, NOW)
        await transition(s, a.id, "RESOLVED", None, NOW)
        # 30 is far below the last alert: no rise, no threshold -> nothing
        assert await evaluate_scores(s, [await make_score(s, gid, 30, "MODERATE")], th, NOW) == []
        # a lower resolved alert makes a +15 rise fire
        a2 = (await evaluate_scores(s, [await make_score(s, gid, 90, "CRITICAL")], th, NOW))[0]
        assert a2.status == "ACTIVE"


async def test_no_alert_for_low_or_no_data(sessions, grid):
    ids = sorted(grid.id_to_h3)[:2]
    async with sessions() as s:
        scores = [await make_score(s, ids[0], 10, "LOW"),
                  await make_score(s, ids[1], None, "NO_DATA")]
        assert await evaluate_scores(s, scores, TH, NOW) == []


async def test_full_lifecycle_history_notes_and_operator(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        user = User(email="op@example.test", full_name="Op", password_hash="x")
        s.add(user)
        await s.flush()
        a = (await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW))[0]
        await transition(s, a.id, "ACKNOWLEDGED", user.id, NOW + timedelta(minutes=1),
                         note="  team dispatched ")
        assert a.assigned_operator_id == user.id
        await add_note(s, a.id, user.id, "pump running", NOW + timedelta(minutes=2))
        await transition(s, a.id, "RESOLVED", user.id, NOW + timedelta(minutes=3),
                         note="water gone")
        await s.commit()
        hist = await get_history(s, a.id)
        assert [(h.from_status, h.to_status, h.note) for h in hist] == [
            (None, "ACTIVE", a.trigger_reason),
            ("ACTIVE", "ACKNOWLEDGED", "team dispatched"),
            ("ACKNOWLEDGED", "ACKNOWLEDGED", "pump running"),
            ("ACKNOWLEDGED", "RESOLVED", "water gone")]
        assert a.status == "RESOLVED"


async def test_invalid_transitions_return_409_and_write_nothing(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        a = (await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW))[0]
        with pytest.raises(AppError) as e:
            await transition(s, a.id, "RESOLVED", None, NOW)  # skipping ACKNOWLEDGED
        assert e.value.status_code == 409
        await transition(s, a.id, "ACKNOWLEDGED", None, NOW)
        with pytest.raises(AppError) as e:
            await transition(s, a.id, "ACKNOWLEDGED", None, NOW)
        assert e.value.status_code == 409
        assert len(await get_history(s, a.id)) == 2


async def test_unknown_alert_and_bad_notes(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        with pytest.raises(AppError) as e:
            await transition(s, 999, "ACKNOWLEDGED", None, NOW)
        assert e.value.status_code == 404
        a = (await evaluate_scores(s, [await make_score(s, gid, 62, "HIGH")], TH, NOW))[0]
        for bad in ("   ", "x" * 2001):
            with pytest.raises(AppError) as e:
                await add_note(s, a.id, None, bad, NOW)
            assert e.value.status_code == 422


async def test_database_itself_refuses_a_second_open_alert(sessions, grid):
    gid = sorted(grid.id_to_h3)[0]
    async with sessions() as s:
        sc = await make_score(s, gid, 62, "HIGH")
        await evaluate_scores(s, [sc], TH, NOW)
        await s.commit()
        s.add(Alert(grid_id=gid, risk_score_id=sc.id, score=62, severity="HIGH",
                    trigger_reason="manual", confidence=80))
        with pytest.raises(IntegrityError):
            await s.flush()


# ---------------- confidence gating (pure rules, no database) ----------------
def test_critical_with_enough_confidence_alerts():
    t = should_alert(90, "CRITICAL", TH, None, low_confidence=False)
    assert t is not None and t.code == "CATEGORY_THRESHOLD"


def test_critical_looking_score_with_low_confidence_does_not_alert():
    assert should_alert(90, "CRITICAL", TH, None, low_confidence=True) is None
    assert should_alert(60, "HIGH", TH, None, low_confidence=True) is None


def test_score_rise_with_low_confidence_does_not_alert():
    assert should_alert(40, "MODERATE", TH, 25, low_confidence=False).code == "SCORE_RISE"
    assert should_alert(40, "MODERATE", TH, 25, low_confidence=True) is None


def test_default_behaviour_is_unchanged_when_confidence_is_not_given():
    assert should_alert(60, "HIGH", TH, None).code == "CATEGORY_THRESHOLD"


def _model_result(**kw):
    from app.risk_engine.config import RiskConfig
    from app.risk_engine.model import WeightedBaselineModel
    from tests.test_risk_engine import NOW as N
    from tests.test_risk_engine import inputs
    return WeightedBaselineModel().score(inputs(**kw), RiskConfig(), TH, N)


def test_a_lone_extreme_water_reading_produces_no_alert_end_to_end():
    r = _model_result(rain=None, elev=None, drain=None, history=None, complaints=None,
                      water=(40.0, 4.0))
    assert should_alert(r.score, r.category, TH, None, low_confidence=r.low_confidence) is None


def test_a_well_supported_critical_cell_still_alerts_end_to_end():
    r = _model_result(rain=(60, 250), water=(40.0, 4.0), elev=0.0, drain=(0, "FAILED", True))
    assert r.category == "CRITICAL" and not r.low_confidence
    trigger = should_alert(r.score, r.category, TH, None, low_confidence=r.low_confidence)
    assert trigger is not None and trigger.code == "CATEGORY_THRESHOLD"


# ---------------- corroborated live signal ----------------
def test_corroborated_low_confidence_score_opens_an_alert_with_a_recorded_reason():
    t = should_alert(100, "CRITICAL", TH, None, low_confidence=True, live_corroborated=True,
                     confidence=47.7)
    assert t is not None and t.code == "CATEGORY_THRESHOLD" and t.low_confidence_exception
    assert "allowed despite low confidence (48%)" in t.reason
    assert "rainfall and water level" in t.reason


def test_normal_alert_has_no_exception_note():
    t = should_alert(90, "CRITICAL", TH, None, low_confidence=False, live_corroborated=True)
    assert t is not None and not t.low_confidence_exception
    assert "low confidence" not in t.reason


def test_low_confidence_without_corroboration_is_still_blocked():
    assert should_alert(100, "CRITICAL", TH, None, low_confidence=True, confidence=30) is None


def test_corroboration_never_creates_an_alert_below_the_alert_level():
    kw = dict(low_confidence=True, live_corroborated=True)
    assert should_alert(30, "MODERATE", TH, None, **kw) is None
    assert should_alert(None, "NO_DATA", TH, None, **kw) is None


def test_corroborated_rise_rule_records_the_exception_too():
    t = should_alert(40, "MODERATE", TH, 25, low_confidence=True, live_corroborated=True)
    assert t.code == "SCORE_RISE" and t.low_confidence_exception


def _pair(rain_age=5, water_age=5, **over):
    from datetime import timedelta

    from app.risk_engine.config import RiskConfig
    from app.risk_engine.model import WeightedBaselineModel
    from tests.test_risk_engine import NOW as N
    from tests.test_risk_engine import live_pair
    cfg = RiskConfig(params=over)
    return WeightedBaselineModel().score(live_pair(rain_age, water_age), cfg, TH, N + timedelta(0))


def _decide(r):
    return should_alert(r.score, r.category, TH, None, low_confidence=r.low_confidence,
                        live_corroborated="LIVE_CORROBORATED" in r.flags, confidence=r.confidence)


def test_end_to_end_fresh_extreme_pair_alerts_but_keeps_low_confidence():
    r = _pair()
    t = _decide(r)
    assert r.low_confidence and t is not None and t.low_confidence_exception


def test_end_to_end_stale_or_old_pair_does_not_alert():
    assert _decide(_pair(rain_age=4 * 60)) is None
    assert _decide(_pair(rain_age=90)) is None


def test_end_to_end_disabled_configuration_does_not_alert():
    assert _decide(_pair(corroborated_live_alerts=False)) is None
