"""/config: risk model weights (versioned), alert/category thresholds, city info."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, envelope, page_params, paginate
from app.core.db import get_session
from app.core.errors import AppError
from app.models import RiskModelConfiguration, RiskThreshold, User
from app.risk_engine.config import FactorParams, Thresholds, validate_weights_sum
from app.risk_engine.orchestrator import ensure_default_config
from app.runtime import Runtime, get_runtime
from app.security.deps import admin, viewer
from app.services.audit import audit

router = APIRouter(prefix="/config", tags=["config"])


class ModelConfigIn(BaseModel):
    weights: dict[str, float]
    factor_params: dict | None = Field(None, description="Omit to keep the current parameters")
    note: str | None = Field(None, max_length=500)

    @field_validator("weights")
    @classmethod
    def _weights_total_100(cls, v: dict[str, float]) -> dict[str, float]:
        validate_weights_sum(v)  # exactly the six factors, none negative, total 100
        return v


async def _authors(session: AsyncSession, rows: list) -> dict[int, str]:
    """Names of the users who saved these versions (shown as "changed by")."""
    ids = {r.created_by for r in rows if r.created_by}
    if not ids:
        return {}
    users = (await session.execute(select(User).where(User.id.in_(ids)))).scalars()
    return {u.id: u.full_name for u in users}


def model_out(r: RiskModelConfiguration, authors: dict[int, str] | None = None) -> dict:
    return {"id": r.id, "version": r.version, "weights": r.weights,
            "factor_params": r.factor_params, "is_active": r.is_active, "note": r.note,
            "created_by": r.created_by,
            "created_by_name": (authors or {}).get(r.created_by) if r.created_by else None,
            "created_at": r.created_at.isoformat()}


def threshold_out(t: RiskThreshold) -> dict:
    return {"id": t.id, "low_max": t.low_max, "moderate_max": t.moderate_max,
            "high_max": t.high_max, "alert_min_category": t.alert_min_category,
            "alert_delta": t.alert_delta,
            "low_confidence_threshold": t.low_confidence_threshold,
            "created_by": t.created_by, "created_at": t.created_at.isoformat()}


@router.get("/model")
async def get_model(_: User = Depends(viewer), session: AsyncSession = Depends(get_session)):
    await ensure_default_config(session)
    await session.commit()
    row = (await session.execute(select(RiskModelConfiguration).where(
        RiskModelConfiguration.is_active))).scalar_one()
    return envelope(model_out(row, await _authors(session, [row])))


@router.get("/model/history")
async def model_history(params: PageParams = Depends(page_params), _: User = Depends(viewer),
                        session: AsyncSession = Depends(get_session)):
    rows, meta = await paginate(
        session, select(RiskModelConfiguration), params,
        {"version": RiskModelConfiguration.version,
         "created_at": RiskModelConfiguration.created_at},
        [RiskModelConfiguration.version.desc()])
    authors = await _authors(session, [r[0] for r in rows])
    return envelope([model_out(r[0], authors) for r in rows], meta)


@router.put("/model")
async def put_model(body: ModelConfigIn, request: Request, user: User = Depends(admin),
                    session: AsyncSession = Depends(get_session),
                    rt: Runtime = Depends(get_runtime)):
    """Save a NEW immutable version and make it active. Old versions stay for audit."""
    await ensure_default_config(session)
    current = (await session.execute(select(RiskModelConfiguration).where(
        RiskModelConfiguration.is_active).with_for_update())).scalar_one()
    try:
        params = FactorParams(**(body.factor_params if body.factor_params is not None
                                 else current.factor_params))
    except ValidationError as exc:
        raise AppError(422, "INVALID_FACTOR_PARAMS", "factor_params are invalid",
                       [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]}
                        for e in exc.errors()]) from None
    next_version = (await session.execute(
        select(func.max(RiskModelConfiguration.version)))).scalar_one() + 1
    await session.execute(update(RiskModelConfiguration).where(
        RiskModelConfiguration.id == current.id).values(is_active=False))
    new = RiskModelConfiguration(version=next_version, weights=body.weights,
                                 factor_params=params.model_dump(), is_active=True,
                                 created_by=user.id, note=body.note)
    session.add(new)
    await session.flush()
    audit(session, request, "config.model_update", actor=user, entity="risk_model_config",
          entity_id=new.version,
          detail={"from_version": current.version, "weights": body.weights})
    await session.commit()
    grid = await rt.get_grid()
    rt.queue.mark(list(grid.id_to_h3))  # background loop rescoring with the new version
    return envelope({**model_out(new, {user.id: user.full_name}), "recalculation": "queued"})


@router.get("/thresholds")
async def get_thresholds(_: User = Depends(viewer),
                         session: AsyncSession = Depends(get_session)):
    await ensure_default_config(session)
    await session.commit()
    row = (await session.execute(select(RiskThreshold).where(RiskThreshold.is_active))
           ).scalar_one()
    return envelope(threshold_out(row))


@router.put("/thresholds")
async def put_thresholds(body: Thresholds, request: Request, user: User = Depends(admin),
                         session: AsyncSession = Depends(get_session),
                         rt: Runtime = Depends(get_runtime)):
    await ensure_default_config(session)
    current = (await session.execute(select(RiskThreshold).where(
        RiskThreshold.is_active).with_for_update())).scalar_one()
    await session.execute(update(RiskThreshold).where(RiskThreshold.id == current.id)
                          .values(is_active=False))
    new = RiskThreshold(is_active=True, created_by=user.id, **body.model_dump())
    session.add(new)
    await session.flush()
    audit(session, request, "config.thresholds_update", actor=user, entity="risk_threshold",
          entity_id=new.id, detail=body.model_dump())
    await session.commit()
    grid = await rt.get_grid()
    rt.queue.mark(list(grid.id_to_h3))
    return envelope({**threshold_out(new), "recalculation": "queued"})


@router.get("/city")
async def get_city(_: User = Depends(viewer), rt: Runtime = Depends(get_runtime)):
    c = rt.city
    return envelope({
        "slug": c.slug, "name": c.name, "timezone": c.timezone,
        "h3_resolution": c.h3_resolution, "is_synthetic": c.is_synthetic,
        "disclaimer": getattr(c, "disclaimer", None),
        "water_stations": [{"id": w.id, "kind": w.kind, "name": w.name, "lat": w.lat,
                            "lon": w.lon, "danger_level_m": w.danger_level_m}
                           for w in c.water_stations]})
