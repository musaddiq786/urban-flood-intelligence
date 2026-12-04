"""/ingestion: accept records (spool first), CSV upload, event log."""
import asyncio
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, File, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, envelope, page_params, paginate
from app.core.db import get_session
from app.core.errors import AppError
from app.ingestion.csv_import import CsvFormatError
from app.ingestion.payloads import Category
from app.ingestion.runner import import_csv
from app.models import IngestionEvent, User
from app.runtime import Runtime, get_runtime
from app.security.deps import operator, operator_resilient, viewer
from app.services.audit import audit

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.get("/events")
async def list_events(category: str | None = None, status: str | None = None,
                      params: PageParams = Depends(page_params), _: User = Depends(viewer),
                      session: AsyncSession = Depends(get_session)):
    stmt = select(IngestionEvent)
    if category:
        stmt = stmt.where(IngestionEvent.category == category.upper())
    if status:
        stmt = stmt.where(IngestionEvent.status == status.upper())
    rows, meta = await paginate(
        session, stmt, params,
        {"created_at": IngestionEvent.created_at, "category": IngestionEvent.category,
         "status": IngestionEvent.status},
        [IngestionEvent.id.desc()])
    return envelope([{"event_id": e.event_id, "category": e.category, "status": e.status,
                      "reason": e.reason, "source_id": e.source_id,
                      "created_at": e.created_at.isoformat()} for e in (r[0] for r in rows)],
                    meta)


@router.post("/csv")
async def upload_csv(request: Request, file: UploadFile = File(...),
                     user: User = Depends(operator),
                     session: AsyncSession = Depends(get_session),
                     rt: Runtime = Depends(get_runtime)):
    """Import a CSV (needs a `category` column). Bad rows are reported, good rows are kept."""
    limit = rt.settings.max_csv_upload_bytes
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise AppError(413, "FILE_TOO_LARGE", f"CSV must be at most {limit} bytes")
    grid = await rt.get_grid()
    try:
        report = await import_csv(session, grid, content, datetime.now(UTC))
    except CsvFormatError as exc:
        raise AppError(422, "INVALID_CSV", str(exc)) from None
    audit(session, request, "ingestion.csv_import", actor=user, entity="ingestion",
          detail={"filename": (file.filename or "")[:120],
                  **{k: report[k] for k in ("total", "accepted", "duplicate", "rejected")}})
    await session.commit()
    if report["accepted"]:
        rt.queue.mark(list(grid.id_to_h3))
    return envelope(report)


@router.post("/{category}", status_code=202)
async def submit_record(category: Category, payload: dict[str, Any] = Body(...),
                        _uid: int = Depends(operator_resilient),
                        rt: Runtime = Depends(get_runtime)):
    """Accept one record into the durable spool and return 202.

    Works while PostgreSQL is down. Processing happens in the background; poll
    `/offline/records` or `/ingestion/events` for the outcome. A repeated record (same
    idempotency key or identical content) returns the original `event_id` with
    `duplicate: true`.
    """
    if len(json.dumps(payload, default=str)) > rt.settings.max_ingest_payload_bytes:
        raise AppError(413, "PAYLOAD_TOO_LARGE", "Record is too large")
    record, duplicate = await asyncio.to_thread(
        rt.spool.enqueue, category.value, payload, datetime.now(UTC))
    return envelope({"event_id": record.event_id, "state": record.state,
                     "duplicate": duplicate, "category": category.value})
