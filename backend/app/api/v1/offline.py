"""/offline: spool health, records, manual retry. None of this needs PostgreSQL."""
import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query

from app.api.common import PageParams, envelope, page_meta, page_params
from app.core.errors import AppError
from app.offline.spool import STATES
from app.runtime import Runtime, get_runtime
from app.security.deps import operator_resilient, viewer_resilient

router = APIRouter(prefix="/offline", tags=["offline"])


@router.get("/health")
async def offline_health(_uid: int = Depends(viewer_resilient),
                         rt: Runtime = Depends(get_runtime)):
    return envelope(await asyncio.to_thread(rt.spool.health, datetime.now(UTC)))


@router.get("/records")
async def list_records(state: str | None = Query(None),
                       params: PageParams = Depends(page_params),
                       _uid: int = Depends(viewer_resilient),
                       rt: Runtime = Depends(get_runtime)):
    if state is not None:
        state = state.upper()
        if state not in STATES:
            raise AppError(422, "INVALID_STATE", f"State must be one of {list(STATES)}")
    total = await asyncio.to_thread(rt.spool.count, state)
    rows = await asyncio.to_thread(rt.spool.list, state, params.page_size, params.offset)
    return envelope([r.as_dict() for r in rows], page_meta(params, total))


@router.post("/records/{event_id}/retry")
async def retry_record(event_id: str, _uid: int = Depends(operator_resilient),
                       rt: Runtime = Depends(get_runtime)):
    """Move a FAILED or DEAD record back to PENDING (attempt counter reset)."""
    record = await asyncio.to_thread(rt.spool.manual_retry, event_id)
    return envelope(record.as_dict())
