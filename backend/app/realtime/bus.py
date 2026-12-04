"""In-process event bus with a bounded replay buffer, and the SSE wire format.

Single-process by design (one uvicorn worker). To run several workers, replace the buffer and
fan-out with Redis streams behind this same interface.
"""
import asyncio
import json
import logging
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

log = logging.getLogger(__name__)

EVENT_TYPES = ("risk_update", "category_change", "alert", "source_health", "heartbeat", "resync")
SUBSCRIBER_QUEUE_SIZE = 200


@dataclass(frozen=True)
class Event:
    id: int
    type: str
    data: dict

    def encode(self) -> str:
        payload = json.dumps(self.data, separators=(",", ":"), default=str)
        return f"id: {self.id}\nevent: {self.type}\ndata: {payload}\n\n"


class EventBus:
    def __init__(self, buffer_size: int = 500) -> None:
        self._buffer: deque[Event] = deque(maxlen=buffer_size)
        self._subscribers: set[asyncio.Queue[Event]] = set()
        self._next_id = 1
        self._evicted_up_to = 0

    def _make(self, type_: str, data: dict) -> Event:
        ev = Event(self._next_id, type_, {**data, "at": datetime.now(UTC).isoformat()})
        self._next_id += 1
        return ev

    def publish(self, type_: str, data: dict) -> Event:
        """Store the event for replay and hand it to every connected subscriber."""
        ev = self._make(type_, data)
        if len(self._buffer) == self._buffer.maxlen:
            self._evicted_up_to = self._buffer[0].id  # this event can no longer be replayed
        self._buffer.append(ev)
        for q in list(self._subscribers):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:
                # A client that cannot keep up is dropped; it reconnects and replays/resyncs.
                self._subscribers.discard(q)
                log.warning("slow SSE subscriber dropped")
        return ev

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def replay_after(self, last_id: int) -> tuple[list[Event], bool]:
        """Events newer than last_id, and whether some were lost (buffer already rolled over)."""
        missed = [e for e in self._buffer if e.id > last_id]
        return missed, last_id < self._evicted_up_to

    async def stream(self, last_event_id: int | None, heartbeat_seconds: float,
                     is_disconnected: Callable[[], Awaitable[bool]]) -> AsyncIterator[str]:
        """Yield SSE text frames: replay first, then live events, with periodic heartbeats."""
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
        # Subscribe BEFORE replaying so nothing published in between is missed.
        self._subscribers.add(queue)
        try:
            last_sent = last_event_id or 0
            if last_event_id is not None:
                missed, lost = self.replay_after(last_event_id)
                if lost:
                    yield self._make("resync", {"reason": "replay buffer exceeded"}).encode()
                for ev in missed:
                    last_sent = ev.id
                    yield ev.encode()
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except TimeoutError:
                    if await is_disconnected():
                        return
                    yield self._make("heartbeat", {}).encode()
                    continue
                if ev.id > last_sent:  # skip events already delivered by the replay
                    last_sent = ev.id
                    yield ev.encode()
        finally:
            self._subscribers.discard(queue)


def parse_last_event_id(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        n = int(value.strip())
    except ValueError:
        return None
    return n if n >= 0 else None
