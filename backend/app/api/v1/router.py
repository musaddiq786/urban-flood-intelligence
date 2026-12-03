"""Central router. Each group lives in its own module and is added here."""
from fastapi import APIRouter

from app.api.v1 import health

api_router = APIRouter()
api_router.include_router(health.router, tags=["system"])
