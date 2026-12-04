"""Central router. Each group lives in its own module and is added here."""
from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    auth,
    config,
    dashboard,
    demo,
    grids,
    health,
    ingestion,
    offline,
    risk,
    stream,
    system,
    users,
)

api_router = APIRouter()
for module in (health, auth, users, dashboard, grids, risk, ingestion, alerts, config, system,
               offline, stream, demo):
    api_router.include_router(module.router)
