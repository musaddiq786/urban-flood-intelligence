"""/demo: load the synthetic scenario and run the storm simulator. Demo mode only, admin only."""
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import envelope
from app.core.db import get_session
from app.core.errors import AppError
from app.demo.seed import DemoModeRequired, require_demo
from app.demo.simulator import MAX_INTERVAL, MIN_INTERVAL
from app.models import User
from app.runtime import Runtime, get_runtime
from app.security.deps import admin, viewer
from app.services.audit import audit

router = APIRouter(prefix="/demo", tags=["demo"])


class StartIn(BaseModel):
    interval_seconds: float = Field(10.0, ge=MIN_INTERVAL, le=MAX_INTERVAL,
                                    description="Seconds between simulated readings")


def _demo_only(rt: Runtime) -> None:
    try:
        require_demo(rt.settings)
    except DemoModeRequired as exc:
        raise AppError(403, "DEMO_MODE_REQUIRED", str(exc)) from None


@router.get("/simulator")
async def simulator_status(_: User = Depends(viewer), rt: Runtime = Depends(get_runtime)):
    """Always readable, so the UI can show whether demo tools exist."""
    return envelope({"available": rt.settings.is_demo and rt.settings.app_env != "production",
                     **rt.simulator.status()})


@router.post("/simulator/start")
async def simulator_start(body: StartIn, request: Request, user: User = Depends(admin),
                          session: AsyncSession = Depends(get_session),
                          rt: Runtime = Depends(get_runtime)):
    _demo_only(rt)
    if rt.simulator.running:
        raise AppError(409, "SIMULATOR_RUNNING", "The simulator is already running")
    await rt.simulator.start(body.interval_seconds)
    audit(session, request, "demo.simulator_start", actor=user, entity="simulator",
          detail={"interval_seconds": body.interval_seconds})
    await session.commit()
    return envelope(rt.simulator.status())


@router.post("/simulator/stop")
async def simulator_stop(request: Request, user: User = Depends(admin),
                         session: AsyncSession = Depends(get_session),
                         rt: Runtime = Depends(get_runtime)):
    _demo_only(rt)
    await rt.simulator.stop()
    audit(session, request, "demo.simulator_stop", actor=user, entity="simulator")
    await session.commit()
    return envelope(rt.simulator.status())


@router.post("/seed")
async def seed(request: Request, user: User = Depends(admin),
               session: AsyncSession = Depends(get_session), rt: Runtime = Depends(get_runtime)):
    """Load the synthetic demo scenario (all six data types) and score every cell."""
    _demo_only(rt)
    summary = await rt.seed_demo()
    audit(session, request, "demo.seed", actor=user, entity="demo", detail={
        "records": summary["records"], "scored_cells": summary["scored_cells"]})
    await session.commit()
    return envelope(summary)
