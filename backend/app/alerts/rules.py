"""Pure alert rules (R5.1-R5.3, R5.7). No database access, so they are easy to test.

DISCLAIMER: alerts are decision support derived from a baseline formula. They are not
official flood warnings.
"""
from dataclasses import dataclass

from app.risk_engine.config import CATEGORIES, Thresholds

ACTIVE, ACKNOWLEDGED, RESOLVED = "ACTIVE", "ACKNOWLEDGED", "RESOLVED"
OPEN_STATUSES = (ACTIVE, ACKNOWLEDGED)

# The only legal moves (R5.1). ACTIVE -> RESOLVED directly is not allowed.
ALLOWED_TRANSITIONS = {ACTIVE: {ACKNOWLEDGED}, ACKNOWLEDGED: {RESOLVED}, RESOLVED: set()}


def can_transition(from_status: str, to_status: str) -> bool:
    return to_status in ALLOWED_TRANSITIONS.get(from_status, set())


def category_rank(category: str) -> int:
    """LOW=0 .. CRITICAL=3. NO_DATA (and anything unknown) is -1 and never alerts."""
    return CATEGORIES.index(category) if category in CATEGORIES else -1


def meets_threshold(category: str, thresholds: Thresholds) -> bool:
    rank = category_rank(category)
    return rank >= 0 and rank >= category_rank(thresholds.alert_min_category)


@dataclass(frozen=True)
class AlertTrigger:
    code: str      # CATEGORY_THRESHOLD | SCORE_RISE
    reason: str    # human readable, stored on the alert
    low_confidence_exception: bool = False  # opened despite low confidence (corroborated)


def should_alert(score: float | None, category: str, thresholds: Thresholds,
                 last_alert_score: float | None, low_confidence: bool = False,
                 live_corroborated: bool = False,
                 confidence: float | None = None) -> AlertTrigger | None:
    """Decide whether a grid with NO open alert needs a new one.

    last_alert_score is the score of the most recent alert for that grid (any status),
    or None if the grid never had one. alert_delta <= 0 disables the rise rule.

    A low-confidence score (confidence below `low_confidence_threshold`) does not open a new
    alert: too little fresh data stands behind it. It is still shown on the map with a
    LOW CONFIDENCE badge, and a normal alert follows once the data supports it.
    The one exception is `live_corroborated`: current rainfall and water level both reach the
    alert level (decided by the risk model, which also rules out stale or single-factor cases).
    The alert then keeps its low-confidence marking and its reason says why it was allowed.
    """
    if score is None or category_rank(category) < 0:
        return None
    if low_confidence and not live_corroborated:
        return None
    note = ""
    if low_confidence:
        shown = "below the threshold" if confidence is None else f"{confidence:.0f}%"
        note = (f"; allowed despite low confidence ({shown}) because current rainfall and "
                "water level both reach the alert level")
    if meets_threshold(category, thresholds):
        return AlertTrigger(
            "CATEGORY_THRESHOLD",
            f"Category {category} reached alert level {thresholds.alert_min_category} "
            f"(score {score:.0f}){note}", low_confidence)
    if (thresholds.alert_delta > 0 and last_alert_score is not None
            and score - last_alert_score >= thresholds.alert_delta):
        return AlertTrigger(
            "SCORE_RISE",
            f"Score rose {score - last_alert_score:.0f} points since the last alert "
            f"({last_alert_score:.0f} to {score:.0f}){note}", low_confidence)
    return None


def is_condition_eased(category: str, thresholds: Thresholds) -> bool:
    """True when an open alert's grid has dropped below the alert level (R5.7)."""
    rank = category_rank(category)
    return rank >= 0 and rank < category_rank(thresholds.alert_min_category)
