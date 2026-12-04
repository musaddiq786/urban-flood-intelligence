"""/risk: latest scores, per-grid history, manual recalculation."""
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.common import PageParams, envelope, page_params, paginate
from app.core.db import get_session
from app.core.errors import AppError
from app.models import RiskScore, User
from app.risk_engine.config import CATEGORIES
from app.runtime import Runtime, get_runtime
from app.security.deps import operator, viewer
from app.services.audit import audit

router = APIRouter(prefix="/risk", tags=["risk"])
SCORE_CATEGORIES = [*CATEGORIES, "NO_DATA"]


def risk_out(s: RiskScore, h3_index: str, detail: bool = False) -> dict:
    expl = dict(s.explanation or {})
    flags = expl.pop("flags", [])
    out = {"h3_index": h3_index, "grid_id": s.grid_id, "score": s.score, "category": s.category,
           "confidence": s.confidence, "low_confidence": s.low_confidence, "flags": flags,
           "calculated_at": s.calculated_at.isoformat(), "model_name": s.model_name,
           "model_version": s.model_version, "explanation": expl,
           "is_synthetic": s.is_synthetic}
    if detail:
        out.update({"factors": s.factors, "inputs_snapshot": s.inputs_snapshot,
                    "config_id": s.config_id, "threshold_id": s.threshold_id, "id": s.id})
    return out


def latest_score_alias():
    """ORM alias over 'newest RiskScore per grid', usable in joins and filters."""
    sub = (select(RiskScore).ext(distinct_on(RiskScore.grid_id))
           .order_by(RiskScore.grid_id, RiskScore.calculated_at.desc(), RiskScore.id.desc())
           .subquery())
    return aliased(RiskScore, sub)


def check_category(category: str | None) -> str | None:
    if category is None:
        return None
    category = category.upper()
    if category not in SCORE_CATEGORIES:
        raise AppError(422, "INVALID_CATEGORY", f"Category must be one of {SCORE_CATEGORIES}")
    return category


@router.get("/latest")
async def latest(category: str | None = None, low_confidence: bool | None = None,
                 min_score: float | None = Query(None, ge=0, le=100),
                 max_score: float | None = Query(None, ge=0, le=100),
                 params: PageParams = Depends(page_params), _: User = Depends(viewer),
                 session: AsyncSession = Depends(get_session),
                 rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    latest_ = latest_score_alias()
    stmt = select(latest_)
    if (cat := check_category(category)):
        stmt = stmt.where(latest_.category == cat)
    if low_confidence is not None:
        stmt = stmt.where(latest_.low_confidence == low_confidence)
    if min_score is not None:
        stmt = stmt.where(latest_.score >= min_score)
    if max_score is not None:
        stmt = stmt.where(latest_.score <= max_score)
    rows, meta = await paginate(
        session, stmt, params,
        {"score": latest_.score, "confidence": latest_.confidence,
         "calculated_at": latest_.calculated_at, "category": latest_.category,
         "grid_id": latest_.grid_id},
        [latest_.score.desc().nulls_last(), latest_.grid_id])
    return envelope([risk_out(r[0], grid.id_to_h3[r[0].grid_id]) for r in rows], meta)


@router.get("/grids/{h3_index}/history")
async def history(h3_index: str, since: datetime | None = None, until: datetime | None = None,
                  params: PageParams = Depends(page_params), _: User = Depends(viewer),
                  session: AsyncSession = Depends(get_session),
                  rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    grid_id = grid.h3_to_id.get(h3_index)
    if grid_id is None:
        raise AppError(404, "GRID_NOT_FOUND", f"Unknown grid {h3_index}")
    stmt = select(RiskScore).where(RiskScore.grid_id == grid_id)
    if since:
        stmt = stmt.where(RiskScore.calculated_at >= since)
    if until:
        stmt = stmt.where(RiskScore.calculated_at <= until)
    rows, meta = await paginate(
        session, stmt, params,
        {"calculated_at": RiskScore.calculated_at, "score": RiskScore.score},
        [RiskScore.calculated_at.desc(), RiskScore.id.desc()])
    return envelope([risk_out(r[0], h3_index) for r in rows], meta)


@router.post("/recalculate")
async def recalculate(request: Request, h3_index: list[str] | None = Query(None),
                      user: User = Depends(operator),
                      session: AsyncSession = Depends(get_session),
                      rt: Runtime = Depends(get_runtime)):
    """Recalculate all grids, or only the given `h3_index` values."""
    grid = await rt.get_grid()
    ids = None
    if h3_index:
        unknown = [h for h in h3_index if h not in grid.h3_to_id]
        if unknown:
            raise AppError(404, "GRID_NOT_FOUND", "Unknown grid(s)", {"h3_index": unknown})
        ids = sorted(grid.h3_to_id[h] for h in h3_index)
    result = await rt.recalculate(ids)
    audit(session, request, "risk.recalculate", actor=user, entity="risk",
          detail={"grids": result["grids"], "scoped": bool(ids)})
    await session.commit()
    return envelope(result)
