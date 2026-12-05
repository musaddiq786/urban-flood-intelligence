"""In-process event bus with a bounded replay buffer, and the SSE wire format.

Single-process by design (one uvicorn worker). To run several workers, replace the buffer and
fan-out with Redis streams behind this same interface.

Event ids on the wire are "<generation>-<sequence>". The generation is random per process, so
after a restart (sequence back at 1) a browser's old Last-Event-ID is recognised as foreign and
answered with `resync`, instead of new events being skipped as "already seen".
"""
import asyncio
import json
import logging
import secrets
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
    generation: str = ""

    @property
    def wire_id(self) -> str:
        return f"{self.generation}-{self.id}"

    def encode(self) -> str:
        payload = json.dumps(self.data, separators=(",", ":"), default=str)
        return f"id: {self.wire_id}\nevent: {self.type}\ndata: {payload}\n\n"


@dataclass(frozen=True)
class LastEventId:
    """A parsed Last-Event-ID. `generation` is None for a bare number (old format)."""
    generation: str | None
    seq: int


class EventBus:
    def __init__(self, buffer_size: int = 500, generation: str | None = None) -> None:
        self._buffer: deque[Event] = deque(maxlen=buffer_size)
        self._subscribers: set[asyncio.Queue[Event]] = set()
        self._next_id = 1
        self._evicted_up_to = 0
        self.generation = generation or secrets.token_hex(6)

    def _make(self, type_: str, data: dict) -> Event:
        ev = Event(self._next_id, type_, {**data, "at": datetime.now(UTC).isoformat()},
                   self.generation)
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

    async def stream(self, last_event_id: LastEventId | None, heartbeat_seconds: float,
                     is_disconnected: Callable[[], Awaitable[bool]]) -> AsyncIterator[str]:
        """Yield SSE text frames: replay first, then live events, with periodic heartbeats."""
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
        # Subscribe BEFORE replaying so nothing published in between is missed.
        self._subscribers.add(queue)
        try:
            last_sent = 0
            if last_event_id is not None and last_event_id.generation != self.generation:
                # The id comes from an earlier process (or the old format): its numbers mean
                # nothing here and what the client missed is gone. Tell it to refetch, then
                # send everything new.
                yield self._make("resync", {"reason": "server restarted"}).encode()
            elif last_event_id is not None:
                last_sent = last_event_id.seq
                missed, lost = self.replay_after(last_event_id.seq)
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


def parse_last_event_id(value: str | None) -> LastEventId | None:
    """"<generation>-<seq>" or a bare "<seq>" (old format, treated as another generation)."""
    if value is None:
        return None
    generation, sep, seq_text = value.strip().rpartition("-")
    if sep and not (generation.isascii() and generation.isalnum()):
        return None  # "-3" (negative), "x--3" or other junk: not an id we issued
    try:
        n = int(seq_text)
    except ValueError:
        return None
    if n < 0 or not seq_text.isdigit():
        return None
    return LastEventId(generation if sep else None, n)
