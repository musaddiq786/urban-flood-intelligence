"""/stream/risk: Server-Sent Events (heartbeat + Last-Event-ID replay).

Browsers' EventSource cannot send an Authorization header, so clients use fetch() with a Bearer
token and read the stream.
"""
from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from app.realtime.bus import parse_last_event_id
from app.runtime import Runtime, get_runtime
from app.security.deps import viewer_resilient

router = APIRouter(prefix="/stream", tags=["stream"])


@router.get("/risk")
async def risk_stream(request: Request, last_event_id: str | None = Header(None),
                      _uid: int = Depends(viewer_resilient),
                      rt: Runtime = Depends(get_runtime)):
    """Events: risk_update, category_change, alert, source_health, heartbeat, resync.

    Send `Last-Event-ID` to replay what you missed. A `resync` event means the replay buffer
    no longer covers your gap, or the server restarted since that id: refetch the data you
    display.

    Authentication uses a short-lived session that is released immediately, so a long-lived
    stream does not hold a database connection.
    """
    frames = rt.bus.stream(parse_last_event_id(last_event_id),
                           rt.settings.sse_heartbeat_seconds, request.is_disconnected)
    return StreamingResponse(frames, media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
