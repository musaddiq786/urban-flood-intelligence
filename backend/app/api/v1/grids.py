"""/grids: cell list, GeoJSON for the map, one cell with its latest score."""
import json

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.alerts.rules import OPEN_STATUSES
from app.api.common import PageParams, envelope, page_params, paginate
from app.api.v1.risk import check_category, latest_score_alias, risk_out
from app.core.db import get_session
from app.core.errors import AppError
from app.models import Alert, GridCell, User
from app.runtime import Runtime, get_runtime
from app.security.deps import viewer

router = APIRouter(prefix="/grids", tags=["grids"])


@router.get("")
async def list_grids(category: str | None = None, params: PageParams = Depends(page_params),
                     _: User = Depends(viewer), session: AsyncSession = Depends(get_session),
                     rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    latest = latest_score_alias()
    stmt = (select(GridCell.h3_index, latest.score, latest.category, latest.confidence,
                   latest.low_confidence, latest.calculated_at)
            .outerjoin(latest, latest.grid_id == GridCell.id)
            .where(GridCell.city_id == grid.city_id))
    if (cat := check_category(category)):
        # A cell that was never scored counts as NO_DATA too.
        stmt = stmt.where(or_(latest.category == cat, latest.category.is_(None))
                          if cat == "NO_DATA" else latest.category == cat)
    rows, meta = await paginate(
        session, stmt, params,
        {"h3_index": GridCell.h3_index, "score": latest.score, "category": latest.category,
         "confidence": latest.confidence},
        [GridCell.h3_index])
    data = [{"h3_index": r.h3_index, "score": r.score, "category": r.category or "NO_DATA",
             "confidence": r.confidence, "low_confidence": bool(r.low_confidence),
             "calculated_at": r.calculated_at.isoformat() if r.calculated_at else None}
            for r in rows]
    return envelope(data, meta)


@router.get("/geojson")
async def geojson(_: User = Depends(viewer), session: AsyncSession = Depends(get_session),
                  rt: Runtime = Depends(get_runtime)):
    """Every cell as a GeoJSON Feature (coordinates are [lon, lat]) with its latest score."""
    grid = await rt.get_grid()
    latest = latest_score_alias()
    rows = (await session.execute(
        select(GridCell.h3_index, func.ST_AsGeoJSON(GridCell.geom), latest.score,
               latest.category, latest.confidence, latest.low_confidence, latest.calculated_at)
        .outerjoin(latest, latest.grid_id == GridCell.id)
        .where(GridCell.city_id == grid.city_id).order_by(GridCell.h3_index))).all()
    features = [{
        "type": "Feature", "id": r[0], "geometry": json.loads(r[1]),
        "properties": {"h3_index": r[0], "score": r[2], "category": r[3] or "NO_DATA",
                       "confidence": r[4], "low_confidence": bool(r[5]),
                       "calculated_at": r[6].isoformat() if r[6] else None}}
        for r in rows]
    return envelope({"type": "FeatureCollection", "features": features})


@router.get("/{h3_index}")
async def grid_detail(h3_index: str, _: User = Depends(viewer),
                      session: AsyncSession = Depends(get_session),
                      rt: Runtime = Depends(get_runtime)):
    grid = await rt.get_grid()
    grid_id = grid.h3_to_id.get(h3_index)
    if grid_id is None:
        raise AppError(404, "GRID_NOT_FOUND", f"Unknown grid {h3_index}")
    cell = (await session.execute(select(GridCell.resolution, func.ST_AsGeoJSON(GridCell.geom),
                                         func.ST_Y(GridCell.centroid), func.ST_X(GridCell.centroid))
                                  .where(GridCell.id == grid_id))).one()
    latest = latest_score_alias()
    score = (await session.execute(select(latest).where(latest.grid_id == grid_id))
             ).scalar_one_or_none()
    alert = (await session.execute(select(Alert).where(
        Alert.grid_id == grid_id, Alert.status.in_(OPEN_STATUSES)))).scalar_one_or_none()
    return envelope({
        "h3_index": h3_index, "resolution": cell[0], "geometry": json.loads(cell[1]),
        "centroid": {"lat": cell[2], "lon": cell[3]},
        "risk": risk_out(score, h3_index, detail=True) if score else None,
        "open_alert": None if alert is None else {
            "id": alert.id, "status": alert.status, "severity": alert.severity,
            "score": alert.score, "condition_eased": alert.condition_eased}})
