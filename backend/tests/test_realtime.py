"""Event bus, replay, heartbeat and the SSE endpoint."""
import asyncio
import json

from app.realtime.bus import EventBus, LastEventId, parse_last_event_id

B = "/api/v1"


async def never_disconnected() -> bool:
    return False


def parse(frame: str) -> dict:
    fields = dict(line.split(": ", 1) for line in frame.strip().split("\n"))
    generation, seq = fields["id"].rsplit("-", 1)
    return {"id": int(seq), "gen": generation, "event": fields["event"],
            "data": json.loads(fields["data"])}


def seen(bus: EventBus, seq: int) -> LastEventId:
    """The Last-Event-ID a browser holds after receiving event `seq` from this bus."""
    return LastEventId(bus.generation, seq)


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
    assert frame.startswith(f"id: {bus.generation}-1\nevent: risk_update\ndata: {{")
    assert frame.endswith("\n\n")
    assert "\n" not in json.loads(frame.split("data: ", 1)[1])["at"]


def test_last_event_id_parsing():
    assert parse_last_event_id("ab12-12") == LastEventId("ab12", 12)
    assert parse_last_event_id(" ab12-0 ") == LastEventId("ab12", 0)
    assert parse_last_event_id("12") == LastEventId(None, 12)  # old format: no generation
    assert parse_last_event_id(None) is None
    for bad in ("abc", "-3", "ab12-", "ab12--3", "ab12-x", ""):
        assert parse_last_event_id(bad) is None, bad


async def test_replay_returns_only_missed_events_in_order():
    bus = EventBus()
    for i in range(5):
        bus.publish("risk_update", {"i": i})
    got = await take(bus.stream(seen(bus, 2), 60, never_disconnected), 3)
    assert [e["id"] for e in got] == [3, 4, 5]
    assert [e["data"]["i"] for e in got] == [2, 3, 4]


async def test_live_events_arrive_after_replay_without_gaps_or_duplicates():
    bus = EventBus()
    bus.publish("risk_update", {"i": 0})
    stream = bus.stream(seen(bus, 0), 60, never_disconnected)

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
    got = await take(bus.stream(seen(bus, 1), 60, never_disconnected), 4)
    assert got[0]["event"] == "resync"
    assert [e["id"] for e in got[1:]] == [4, 5, 6]
    ok = await take(bus.stream(seen(bus, 3), 60, never_disconnected), 3)  # 4..6 all still buffered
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
    last = f"{api.rt.bus.generation}-1"
    status, headers, events = await read_stream(app, {**viewer, "Last-Event-ID": last}, 2)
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


# ---------------- restarts: ids from an earlier process ----------------
def test_each_bus_has_its_own_generation_and_ids_carry_it():
    a, b = EventBus(), EventBus()
    assert a.generation != b.generation
    assert a.publish("alert", {}).encode().startswith(f"id: {a.generation}-1\n")


async def test_reconnect_after_restart_gets_resync_then_new_events():
    """Regression: the restarted server counts from 1 again; a browser that last saw event 900
    of the old process must not have new events 1, 2, ... skipped as already seen."""
    old = EventBus()
    for _ in range(3):
        old.publish("risk_update", {})
    stale = parse_last_event_id(old.publish("alert", {}).wire_id)

    new = EventBus()  # the restarted process
    new.publish("risk_update", {"before_reconnect": True})
    stream = new.stream(LastEventId(stale.generation, 900), 60, never_disconnected)
    task = asyncio.create_task(take(stream, 2))
    await asyncio.sleep(0.05)
    new.publish("alert", {"i": 1})
    got = await task
    assert got[0]["event"] == "resync" and got[0]["data"]["reason"] == "server restarted"
    assert got[0]["gen"] == new.generation  # the browser now holds a current id
    assert got[1]["event"] == "alert" and got[1]["data"]["i"] == 1


async def test_old_numeric_last_event_id_is_answered_with_resync():
    bus = EventBus()
    bus.publish("risk_update", {})
    stream = bus.stream(parse_last_event_id("1"), 60, never_disconnected)
    task = asyncio.create_task(take(stream, 2))
    await asyncio.sleep(0.05)
    bus.publish("alert", {"new": True})
    got = await task
    assert [e["event"] for e in got] == ["resync", "alert"]


async def test_resync_id_from_a_new_generation_resumes_normally():
    bus = EventBus()
    first = await take(bus.stream(LastEventId("gone", 5), 60, never_disconnected), 1)
    assert first[0]["event"] == "resync"
    bus.publish("risk_update", {"i": 1})
    again = await take(bus.stream(seen(bus, first[0]["id"]), 60, never_disconnected), 1)
    assert again[0]["event"] == "risk_update"  # replayed, no second resync


async def test_endpoint_resyncs_a_browser_from_before_a_restart(api, make_user):
    from app.main import app
    viewer, _ = await make_user("VIEWER")
    api.rt.bus.publish("risk_update", {"i": 0})
    status, _, events = await read_stream(app, {**viewer, "Last-Event-ID": "0123abcd-950"}, 1)
    assert status == 200
    assert events[0]["event"] == "resync" and events[0]["gen"] == api.rt.bus.generation