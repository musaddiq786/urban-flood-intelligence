"""risk_model_configurations, risk_thresholds, risk_scores, alerts, alert_history,
ingestion_events, audit_logs."""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, utcnow


class RiskModelConfiguration(Base, TimestampMixin):
    """Immutable versions: saving a change inserts a new row and flips is_active."""
    __tablename__ = "risk_model_configurations"
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, unique=True)
    weights: Mapped[dict] = mapped_column(JSONB)
    factor_params: Mapped[dict] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    __table_args__ = (
        Index("uq_one_active_model_config", "is_active", unique=True,
              postgresql_where=text("is_active")),
    )


class RiskThreshold(Base, TimestampMixin):
    __tablename__ = "risk_thresholds"
    id: Mapped[int] = mapped_column(primary_key=True)
    low_max: Mapped[float] = mapped_column(Float, default=24)
    moderate_max: Mapped[float] = mapped_column(Float, default=49)
    high_max: Mapped[float] = mapped_column(Float, default=74)
    alert_min_category: Mapped[str] = mapped_column(String(16), default="HIGH")
    alert_delta: Mapped[float] = mapped_column(Float, default=15)
    low_confidence_threshold: Mapped[float] = mapped_column(Float, default=50)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    __table_args__ = (
        Index("uq_one_active_threshold", "is_active", unique=True,
              postgresql_where=text("is_active")),
    )


class RiskScore(Base):
    __tablename__ = "risk_scores"
    id: Mapped[int] = mapped_column(primary_key=True)
    grid_id: Mapped[int] = mapped_column(ForeignKey("grid_cells.id"))
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # NULL when NO_DATA
    category: Mapped[str] = mapped_column(String(16))  # LOW..CRITICAL | NO_DATA
    confidence: Mapped[float] = mapped_column(Float)
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    model_name: Mapped[str] = mapped_column(String(64))
    model_version: Mapped[str] = mapped_column(String(32))
    config_id: Mapped[int] = mapped_column(ForeignKey("risk_model_configurations.id"))
    threshold_id: Mapped[int] = mapped_column(ForeignKey("risk_thresholds.id"))
    factors: Mapped[list] = mapped_column(JSONB)  # per-factor contribution rows
    explanation: Mapped[dict] = mapped_column(JSONB)  # {"en": "...", "mr": "..."}
    inputs_snapshot: Mapped[dict] = mapped_column(JSONB)  # raw inputs -> reproducible
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ix_risk_grid_time", "grid_id", "calculated_at"),)


class Alert(Base, TimestampMixin):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    grid_id: Mapped[int] = mapped_column(ForeignKey("grid_cells.id"), index=True)
    risk_score_id: Mapped[int] = mapped_column(ForeignKey("risk_scores.id"))
    score: Mapped[float] = mapped_column(Float)
    severity: Mapped[str] = mapped_column(String(16))
    trigger_reason: Mapped[str] = mapped_column(String(300))
    confidence: Mapped[float] = mapped_column(Float)
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", index=True)
    assigned_operator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    condition_eased: Mapped[bool] = mapped_column(Boolean, default=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only one open alert per grid, enforced by the database itself.
    __table_args__ = (
        Index("uq_one_open_alert_per_grid", "grid_id", unique=True,
              postgresql_where=text("status IN ('ACTIVE','ACKNOWLEDGED')")),
    )


class AlertHistory(Base):
    __tablename__ = "alert_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IngestionEvent(Base):
    """One row per record that went through ingestion, including rejected and duplicates."""
    __tablename__ = "ingestion_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    category: Mapped[str] = mapped_column(String(32), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(16), index=True)  # ACCEPTED | REJECTED
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    raw_payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    entity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
