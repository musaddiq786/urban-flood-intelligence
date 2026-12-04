"""Event bus, replay, heartbeat and the SSE endpoint."""
import asyncio
import json

from app.realtime.bus import EventBus, parse_last_event_id

B = "/api/v1"


async def never_disconnected() -> bool:
    return False


def parse(frame: str) -> dict:
    fields = dict(line.split(": ", 1) for line in frame.strip().split("\n"))
    return {"id": int(fields["id"]), "event": fields["event"], "data": json.loads(fields["data"])}


async def take(gen, n, timeout=2.0):
    out = []
    async with asyncio.timeout(timeout):
        async for frame in gen:
            out.append(parse(frame))
            if len(out) == n:
                break
    return out


def test_ids_increase_and_frames_follow_sse_format():
    bus = EventBus()
    a, b = bus.publish("risk_update", {"n": 1}), bus.publish("alert", {"n": 2})
    assert (a.id, b.id) == (1, 2)
    frame = a.encode()
    assert frame.startswith("id: 1\nevent: risk_update\ndata: {") and frame.endswith("\n\n")
    assert "\n" not in json.loads(frame.split("data: ", 1)[1])["at"]


def test_last_event_id_parsing():
    assert parse_last_event_id("12") == 12 and parse_last_event_id(" 0 ") == 0
    assert parse_last_event_id(None) is None
    assert parse_last_event_id("abc") is None and parse_last_event_id("-3") is None


async def test_replay_returns_only_missed_events_in_order():
    bus = EventBus()
    for i in range(5):
        bus.publish("risk_update", {"i": i})
    got = await take(bus.stream(2, 60, never_disconnected), 3)
    assert [e["id"] for e in got] == [3, 4, 5]
    assert [e["data"]["i"] for e in got] == [2, 3, 4]


async def test_live_events_arrive_after_replay_without_gaps_or_duplicates():
    bus = EventBus()
    bus.publish("risk_update", {"i": 0})
    stream = bus.stream(0, 60, never_disconnected)

    async def publish_later():
        await asyncio.sleep(0.05)
        bus.publish("alert", {"i": 1})
        bus.publish("category_change", {"i": 2})

    task = asyncio.create_task(publish_later())
    got = await take(stream, 3)
    await task
    assert [e["id"] for e in got] == [1, 2, 3]
    assert [e["event"] for e in got] == ["risk_update", "alert", "category_change"]


async def test_new_client_without_last_event_id_gets_only_new_events():
    bus = EventBus()
    bus.publish("risk_update", {"old": True})
    stream = bus.stream(None, 60, never_disconnected)
    task = asyncio.create_task(take(stream, 1))
    await asyncio.sleep(0.05)
    bus.publish("alert", {"new": True})
    assert (await task)[0]["data"]["new"] is True


async def test_heartbeat_is_sent_when_idle_and_is_not_replayed():
    bus = EventBus()
    got = await take(bus.stream(None, 0.05, never_disconnected), 2)
    assert [e["event"] for e in got] == ["heartbeat", "heartbeat"]
    assert got[1]["id"] > got[0]["id"]
    assert bus.replay_after(0) == ([], False)  # heartbeats never fill the replay buffer


async def test_resync_is_sent_when_the_buffer_no_longer_covers_the_gap():
    bus = EventBus(buffer_size=3)
    for i in range(6):
        bus.publish("risk_update", {"i": i})  # ids 1..6, buffer keeps 4..6
    got = await take(bus.stream(1, 60, never_disconnected), 4)
    assert got[0]["event"] == "resync"
    assert [e["id"] for e in got[1:]] == [4, 5, 6]
    ok = await take(bus.stream(3, 60, never_disconnected), 3)  # 4..6 all still buffered
    assert [e["event"] for e in ok] == ["risk_update"] * 3


async def test_stream_stops_and_unsubscribes_when_client_disconnects():
    bus = EventBus()
    gone = {"v": False}

    async def disconnected():
        return gone["v"]

    frames = []

    async def run():
        async for f in bus.stream(None, 0.05, disconnected):
            frames.append(f)

    task = asyncio.create_task(run())
    await asyncio.sleep(0.02)
    assert bus.subscriber_count == 1
    gone["v"] = True
    await asyncio.wait_for(task, 2)
    assert bus.subscriber_count == 0


async def test_slow_subscriber_is_dropped_instead_of_blocking_publishers():
    bus = EventBus()
    stream = bus.stream(None, 60, never_disconnected)
    first = asyncio.create_task(stream.__anext__())
    await asyncio.sleep(0.01)
    for i in range(300):  # more than the per-subscriber queue holds
        bus.publish("risk_update", {"i": i})
    await first
    assert bus.subscriber_count == 0
    await stream.aclose()


# ---------------- HTTP endpoint (raw ASGI so the stream can be read incrementally) ----------
async def read_stream(app, headers: dict, frames_wanted: int, timeout: float = 5.0):
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
             "scheme": "http", "path": f"{B}/stream/risk", "raw_path": f"{B}/stream/risk".encode(),
             "query_string": b"", "root_path": "", "client": ("127.0.0.1", 5000),
             "server": ("test", 80),
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    disconnect, sent_request = asyncio.Event(), False
    status, response_headers, text = None, {}, ""

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status, text
        if message["type"] == "http.response.start":
            status = message["status"]
            response_headers.update({k.decode(): v.decode() for k, v in message["headers"]})
        elif message["type"] == "http.response.body":
            text += message.get("body", b"").decode()
            if text.count("\n\n") >= frames_wanted:
                disconnect.set()

    await asyncio.wait_for(app(scope, receive, send), timeout)
    return status, response_headers, [parse(f) for f in text.split("\n\n") if f.strip()]


async def test_endpoint_streams_events_with_replay(api, make_user):
    from app.main import app
    viewer, _ = await make_user("VIEWER")
    for i in range(3):
        api.rt.bus.publish("risk_update", {"i": i})
    status, headers, events = await read_stream(app, {**viewer, "Last-Event-ID": "1"}, 2)
    assert status == 200 and headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache" and headers["x-request-id"]
    assert [e["id"] for e in events] == [2, 3]


async def test_endpoint_sends_heartbeats(api, make_user, monkeypatch):
    from app.main import app
    viewer, _ = await make_user("VIEWER")
    monkeypatch.setattr(api.rt.settings, "sse_heartbeat_seconds", 0.05)
    _, _, events = await read_stream(app, viewer, 2)
    assert [e["event"] for e in events] == ["heartbeat", "heartbeat"]
    assert api.rt.bus.subscriber_count == 0  # cleaned up after the client left
