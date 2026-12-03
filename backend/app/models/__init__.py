"""Import every model so Alembic and Base.metadata see them."""
from app.models.base import Base
from app.models.geo import CityConfiguration, DataSource, GridCell
from app.models.observations import (
    CitizenComplaint,
    DrainageObservation,
    ElevationObservation,
    HistoricalFloodEvent,
    RainfallObservation,
    WaterLevelObservation,
)
from app.models.ops import (
    Alert,
    AlertHistory,
    AuditLog,
    IngestionEvent,
    RiskModelConfiguration,
    RiskScore,
    RiskThreshold,
)
from app.models.user import RefreshToken, Role, User, UserRole

__all__ = [
    "Alert", "AlertHistory", "AuditLog", "Base", "CitizenComplaint", "CityConfiguration",
    "DataSource", "DrainageObservation", "ElevationObservation", "GridCell",
    "HistoricalFloodEvent", "IngestionEvent", "RainfallObservation", "RefreshToken", "Role",
    "RiskModelConfiguration", "RiskScore", "RiskThreshold", "User", "UserRole",
    "WaterLevelObservation",
]
