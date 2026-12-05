"""Endpoint behaviour with real data: risk, grids, dashboard, alerts, config, ingestion, offline."""
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import override_sessionmaker
from app.ingestion.payloads import Category
from app.ingestion.service import ingest
from app.offline.worker import SpoolWorker, make_db_handler

B = "/api/v1"
WEIGHTS_OK = {"rainfall": 40, "water_level": 20, "elevation": 10, "drainage": 10,
              "historical": 15, "complaints": 5}


# The seeded cell has rain and drainage only (a single elevation gives no city-wide range, so
# it counts as missing): it scores Critical at about 43% confidence. Since the confidence gate
# such a cell opens no alert at the default low-confidence threshold of 50. Tests that need an
# alert from it set this operator-configurable threshold through the API, as an admin would.
ALERTABLE_CONFIDENCE = {"low_confidence_threshold": 40}


async def seed(sessions, grid, idx=0, rain=(40, 150)) -> str:
    """Rain + elevation + drainage for one cell, observed 5 minutes ago. Returns its h3 index."""
    now = datetime.now(UTC)
    h3 = sorted(grid.h3_to_id)[idx]
    base = {"source": "demo", "observed_at": (now - timedelta(minutes=5)).isoformat(),
            "h3_index": h3, "is_synthetic": True}
    async with sessions() as s:
        await ingest(s, grid, Category.RAINFALL,
                     {**base, "intensity_mm_per_hr": rain[0], "accumulated_mm": rain[1]}, now)
        await ingest(s, grid, Category.ELEVATION,
                     {**base, "elevation_m": 2.0, "elevation_source": "demo-dem"}, now)
        await ingest(s, grid, Category.DRAINAGE,
                     {**base, "capacity_score": 30, "condition": "POOR", "blocked": True}, now)
        await s.commit()
    return h3


# ---------------- risk, grids, dashboard ----------------
async def test_recalculate_then_read_risk_grids_and_dashboard(api, make_user, sessions, grid):
    h3 = await seed(sessions, grid)
    op, _ = await make_user("OPERATOR")
    admin, _ = await make_user("ADMIN")
    t = await api.put(f"{B}/config/thresholds", json=ALERTABLE_CONFIDENCE, headers=admin)
    assert t.status_code == 200
    r = await api.post(f"{B}/risk/recalculate", headers=op)
    assert r.status_code == 200 and r.json()["data"]["grids"] == len(grid.id_to_h3)

    dash = (await api.get(f"{B}/dashboard/summary", headers=op)).json()
    d = dash["data"]
    assert d["total_grids"] == sum(d["risk_counts"].values()) == len(grid.id_to_h3)
    assert d["risk_counts"]["NO_DATA"] == len(grid.id_to_h3) - 1
    assert d["city"]["is_synthetic"] and d["mode"] == "demo" and dash["disclaimer"]
    assert d["last_calculated_at"] and d["offline_buffer"]["counts"]["PENDING"] == 0

    page = (await api.get(f"{B}/risk/latest?page_size=5", headers=op)).json()
    assert len(page["data"]) == 5 and page["meta"]["total"] == len(grid.id_to_h3)
    assert page["data"][0]["h3_index"] == h3 and page["data"][0]["score"] is not None
    first = page["data"][0]
    assert first["explanation"]["en"] and first["explanation"]["mr"] and "flags" in first

    nd = (await api.get(f"{B}/risk/latest?category=no_data", headers=op)).json()
    assert nd["meta"]["total"] == len(grid.id_to_h3) - 1
    lo = first["score"] - 1
    scored = (await api.get(f"{B}/risk/latest?min_score={lo}", headers=op)).json()
    assert [x["h3_index"] for x in scored["data"]] == [h3]
    bad = await api.get(f"{B}/risk/latest?sort=bogus", headers=op)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_SORT"
    assert (await api.get(f"{B}/risk/latest?category=nope", headers=op)).status_code == 422
    assert (await api.get(f"{B}/risk/latest?page=0", headers=op)).status_code == 422
    assert (await api.get(f"{B}/risk/latest?page_size=1000", headers=op)).status_code == 422

    gj = (await api.get(f"{B}/grids/geojson", headers=op)).json()["data"]
    assert gj["type"] == "FeatureCollection" and len(gj["features"]) == len(grid.id_to_h3)
    feat = next(f for f in gj["features"] if f["id"] == h3)
    lon, lat = feat["geometry"]["coordinates"][0][0]
    assert 72.8 < lon < 73.0 and 19.0 < lat < 19.2  # GeoJSON order is [lon, lat]
    assert feat["properties"]["score"] == first["score"]

    cells = (await api.get(f"{B}/grids?category=NO_DATA&page_size=100", headers=op)).json()
    assert cells["meta"]["total"] == len(grid.id_to_h3) - 1

    detail = (await api.get(f"{B}/grids/{h3}", headers=op)).json()["data"]
    assert detail["risk"]["factors"] and detail["risk"]["inputs_snapshot"]
    # 40 mm/h, 2 m elevation and a blocked drain is serious enough to alert at the default level
    assert detail["open_alert"]["status"] == "ACTIVE" and detail["open_alert"]["severity"] == (
        detail["risk"]["category"])
    assert d["open_alerts"]["ACTIVE"] == 1
    assert (await api.get(f"{B}/grids/8800000000000ff", headers=op)).status_code == 404

    await api.post(f"{B}/risk/recalculate?h3_index={h3}", headers=op)
    hist = (await api.get(f"{B}/risk/grids/{h3}/history", headers=op)).json()
    assert hist["meta"]["total"] == 2
    assert hist["data"][0]["calculated_at"] >= hist["data"][1]["calculated_at"]
    unknown = await api.post(f"{B}/risk/recalculate?h3_index=nope", headers=op)
    assert unknown.status_code == 404


async def test_no_data_is_reported_not_hidden(api, make_user):
    op, _ = await make_user("OPERATOR")
    await api.post(f"{B}/risk/recalculate", headers=op)
    page = (await api.get(f"{B}/risk/latest?page_size=3", headers=op)).json()
    assert {x["category"] for x in page["data"]} == {"NO_DATA"}
    assert all(x["score"] is None for x in page["data"])


# ---------------- alerts ----------------
async def test_alert_lifecycle_through_the_api(api, make_user, sessions, grid):
    h3 = await seed(sessions, grid)
    admin, _ = await make_user("ADMIN")
    op, op_user = await make_user("OPERATOR")
    viewer, _ = await make_user("VIEWER")

    bad = await api.put(f"{B}/config/thresholds", json={"low_max": 80, "moderate_max": 50},
                        headers=admin)
    assert bad.status_code == 422
    ok = await api.put(f"{B}/config/thresholds",
                       json={"alert_min_category": "LOW", **ALERTABLE_CONFIDENCE},
                       headers=admin)
    assert ok.status_code == 200 and ok.json()["data"]["alert_min_category"] == "LOW"

    await api.post(f"{B}/risk/recalculate", headers=op)
    await api.post(f"{B}/risk/recalculate", headers=op)  # same conditions: no second alert
    alerts = (await api.get(f"{B}/alerts?open_only=true", headers=viewer)).json()
    assert alerts["meta"]["total"] == 1 and alerts["disclaimer"]
    alert = alerts["data"][0]
    assert alert["h3_index"] == h3 and alert["status"] == "ACTIVE" and alert["trigger_reason"]
    aid = alert["id"]
    assert any(e.type == "alert" and e.data["action"] == "created" for e in api.rt.bus._buffer)

    assert (await api.get(f"{B}/alerts?severity=bogus", headers=viewer)).status_code == 422
    assert (await api.get(f"{B}/alerts?status=resolved", headers=viewer)).json()["meta"][
        "total"] == 0
    assert (await api.get(f"{B}/grids/{h3}", headers=viewer)).json()["data"]["open_alert"][
        "id"] == aid

    assert (await api.patch(f"{B}/alerts/{aid}", json={"status": "ACKNOWLEDGED"},
                            headers=viewer)).status_code == 403
    skip = await api.patch(f"{B}/alerts/{aid}", json={"status": "RESOLVED"}, headers=op)
    assert skip.status_code == 409 and skip.json()["error"]["code"] == "INVALID_ALERT_TRANSITION"
    for body in ({}, {"status": "ACTIVE"}, {"status": "ACKNOWLEDGED", "note": "x" * 2001}):
        assert (await api.patch(f"{B}/alerts/{aid}", json=body, headers=op)).status_code == 422

    ack = await api.patch(f"{B}/alerts/{aid}", json={"status": "ACKNOWLEDGED",
                                                     "note": "crew sent"}, headers=op)
    assert ack.status_code == 200
    assert ack.json()["data"]["assigned_operator_id"] == op_user.id
    await api.patch(f"{B}/alerts/{aid}", json={"note": "pump started"}, headers=op)
    done = await api.patch(f"{B}/alerts/{aid}", json={"status": "RESOLVED"}, headers=op)
    again = await api.patch(f"{B}/alerts/{aid}", json={"status": "RESOLVED"}, headers=op)
    assert again.status_code == 409
    history = done.json()["data"]["history"]
    assert [(h["from_status"], h["to_status"]) for h in history] == [
        (None, "ACTIVE"), ("ACTIVE", "ACKNOWLEDGED"), ("ACKNOWLEDGED", "ACKNOWLEDGED"),
        ("ACKNOWLEDGED", "RESOLVED")]
    assert history[1]["note"] == "crew sent" and history[1]["actor_id"] == op_user.id
    assert (await api.get(f"{B}/alerts/99999", headers=viewer)).status_code == 404

    audit = (await api.get(f"{B}/system/audit-logs?action=alert.resolve", headers=admin)).json()
    assert audit["meta"]["total"] == 1 and audit["data"][0]["actor_id"] == op_user.id


# ---------------- config ----------------
async def test_model_config_validation_versioning_and_effect(api, make_user, sessions, grid):
    h3 = await seed(sessions, grid)
    admin, _ = await make_user("ADMIN")
    viewer, _ = await make_user("VIEWER")
    await api.post(f"{B}/risk/recalculate", headers=admin)
    before = (await api.get(f"{B}/grids/{h3}", headers=viewer)).json()["data"]["risk"]["score"]

    assert (await api.get(f"{B}/config/model", headers=viewer)).json()["data"]["version"] == 1
    for weights in ({**WEIGHTS_OK, "rainfall": 41},          # totals 101
                    {k: v for k, v in WEIGHTS_OK.items() if k != "rainfall"},
                    {**WEIGHTS_OK, "extra": 0},
                    {**WEIGHTS_OK, "rainfall": 50, "complaints": -5}):
        r = await api.put(f"{B}/config/model", json={"weights": weights}, headers=admin)
        assert r.status_code == 422, weights
    assert (await api.put(f"{B}/config/model", json={"weights": WEIGHTS_OK},
                          headers=viewer)).status_code == 403
    bad_params = await api.put(f"{B}/config/model", headers=admin, json={
        "weights": WEIGHTS_OK, "factor_params": {"rain_intensity_max_mm_hr": -1}})
    assert bad_params.status_code == 422 and bad_params.json()["error"]["code"] == \
        "INVALID_FACTOR_PARAMS"

    saved = await api.put(f"{B}/config/model", json={"weights": WEIGHTS_OK, "note": "more rain"},
                          headers=admin)
    assert saved.status_code == 200
    data = saved.json()["data"]
    assert data["version"] == 2 and data["is_active"] and data["recalculation"] == "queued"
    assert len(api.rt.queue) == len(grid.id_to_h3)

    assert (await api.get(f"{B}/config/model", headers=viewer)).json()["data"]["version"] == 2
    hist = (await api.get(f"{B}/config/model/history", headers=viewer)).json()
    assert [v["version"] for v in hist["data"]] == [2, 1]
    assert [v["is_active"] for v in hist["data"]] == [True, False]
    assert hist["data"][0]["created_by_name"] == "Admin"  # who changed it
    assert hist["data"][1]["created_by_name"] is None      # version 1 was created by the system

    await api.post(f"{B}/risk/recalculate", headers=admin)
    after = (await api.get(f"{B}/grids/{h3}", headers=viewer)).json()["data"]["risk"]
    assert after["score"] != before and after["config_id"] != 1


async def test_thresholds_and_city_endpoints(api, make_user):
    viewer, _ = await make_user("VIEWER")
    t = (await api.get(f"{B}/config/thresholds", headers=viewer)).json()["data"]
    assert (t["low_max"], t["moderate_max"], t["high_max"], t["alert_min_category"]) == (
        24, 49, 74, "HIGH")
    city = (await api.get(f"{B}/config/city", headers=viewer)).json()["data"]
    assert city["is_synthetic"] and city["water_stations"][0]["danger_level_m"] == 4.0
    info = (await api.get(f"{B}/system/info", headers=viewer)).json()["data"]
    assert info["mode"] == "demo" and info["environment"] == "test"


# ---------------- ingestion + offline ----------------
def rain_payload(h3, **extra):
    return {"source": "gauge-1", "observed_at": (datetime.now(UTC) - timedelta(minutes=2)
                                                 ).isoformat(), "h3_index": h3,
            "intensity_mm_per_hr": 30, "accumulated_mm": 90, "is_synthetic": True, **extra}


async def test_post_goes_to_spool_then_worker_stores_it_once(api, make_user, sessions, grid):
    op, _ = await make_user("OPERATOR")
    h3 = sorted(grid.h3_to_id)[0]
    payload = rain_payload(h3)
    r = await api.post(f"{B}/ingestion/RAINFALL", json=payload, headers=op)
    assert r.status_code == 202
    first = r.json()["data"]
    assert first["state"] == "PENDING" and first["duplicate"] is False
    dup = (await api.post(f"{B}/ingestion/RAINFALL", json=payload, headers=op)).json()["data"]
    assert dup["duplicate"] is True and dup["event_id"] == first["event_id"]
    assert (await api.get(f"{B}/offline/health", headers=op)).json()["data"]["backlog"] == 1

    worker = SpoolWorker(api.rt.spool, make_db_handler(sessions, grid, api.rt.queue))
    assert (await worker.run_once())["processed"] == 1
    assert (await worker.run_once())["processed"] == 0
    assert api.rt.queue.drain() == [grid.h3_to_id[h3]]

    events = (await api.get(f"{B}/ingestion/events?status=accepted", headers=op)).json()
    assert events["meta"]["total"] == 1 and events["data"][0]["event_id"] == first["event_id"]
    done = (await api.get(f"{B}/offline/records?state=processed", headers=op)).json()
    assert done["meta"]["total"] == 1 and done["data"][0]["outcome"] == "ACCEPTED"
    assert (await api.get(f"{B}/offline/records?state=nope", headers=op)).status_code == 422


async def test_invalid_record_is_accepted_for_spooling_but_rejected_on_processing(
        api, make_user, sessions, grid):
    op, _ = await make_user("OPERATOR")
    h3 = sorted(grid.h3_to_id)[0]
    r = await api.post(f"{B}/ingestion/RAINFALL", json=rain_payload(h3, intensity_mm_per_hr=-4),
                       headers=op)
    assert r.status_code == 202
    await SpoolWorker(api.rt.spool, make_db_handler(sessions, grid)).run_once()
    ev = (await api.get(f"{B}/ingestion/events?status=REJECTED", headers=op)).json()
    assert ev["meta"]["total"] == 1 and "intensity" in ev["data"][0]["reason"].lower()


async def test_ingestion_input_limits(api, make_user, monkeypatch):
    op, _ = await make_user("OPERATOR")
    assert (await api.post(f"{B}/ingestion/NOT_A_CATEGORY", json={}, headers=op)
            ).status_code == 422
    assert (await api.post(f"{B}/ingestion/RAINFALL", content=b"[1,2]", headers={
        **op, "content-type": "application/json"})).status_code == 422
    monkeypatch.setattr(api.rt.settings, "max_ingest_payload_bytes", 50)
    big = await api.post(f"{B}/ingestion/RAINFALL", json={"x": "y" * 100}, headers=op)
    assert big.status_code == 413 and big.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_csv_upload_reports_each_row_and_validates_file(api, make_user, monkeypatch):
    op, _ = await make_user("OPERATOR")
    csv = ("category,source,observed_at,lat,lon,intensity_mm_per_hr,accumulated_mm\n"
           "RAINFALL,csv-src,2026-07-01T11:00:00+00:00,19.07,72.875,10,20\n"
           "RAINFALL,csv-src,2026-07-01T11:10:00+00:00,19.07,72.875,-1,22\n")
    r = await api.post(f"{B}/ingestion/csv", headers=op,
                       files={"file": ("rain.csv", csv.encode(), "text/csv")})
    rep = r.json()["data"]
    assert r.status_code == 200 and (rep["total"], rep["accepted"], rep["rejected"]) == (2, 1, 1)
    assert rep["rows"][1]["status"] == "REJECTED" and rep["rows"][1]["reasons"]
    bad = await api.post(f"{B}/ingestion/csv", headers=op,
                         files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_CSV"
    monkeypatch.setattr(api.rt.settings, "max_csv_upload_bytes", 10)
    big = await api.post(f"{B}/ingestion/csv", headers=op,
                         files={"file": ("x.csv", csv.encode(), "text/csv")})
    assert big.status_code == 413


async def test_data_sources_health_endpoint(api, make_user, sessions, grid):
    viewer, _ = await make_user("VIEWER")
    await seed(sessions, grid)
    src = (await api.get(f"{B}/health/data-sources", headers=viewer)).json()["data"]
    assert [s["key"] for s in src] == ["demo"] and src[0]["status"] == "OK"
    assert src[0]["is_synthetic"] and src[0]["freshness_seconds"] < 3600


async def test_failed_records_can_be_retried_by_an_operator(api, make_user):
    op, _ = await make_user("OPERATOR")
    viewer, _ = await make_user("VIEWER")
    rec, _ = api.rt.spool.enqueue("RAINFALL", {"source": "s", "n": 1}, datetime.now(UTC))
    for _ in range(3):
        api.rt.spool.mark_failed(rec.event_id, datetime.now(UTC), "PROCESSING_ERROR", "bug")
    assert api.rt.spool.get(rec.event_id).state == "DEAD"
    url = f"{B}/offline/records/{rec.event_id}/retry"
    assert (await api.post(url, headers=viewer)).status_code == 403
    r = await api.post(url, headers=op)
    assert r.status_code == 200 and r.json()["data"]["state"] == "PENDING"
    assert (await api.post(url, headers=op)).status_code == 409  # PENDING cannot be retried
    assert (await api.post(f"{B}/offline/records/zzz/retry", headers=op)).status_code == 404


async def test_database_outage_acceptance(api, make_user, sessions, grid):
    """R8 acceptance: DB down -> POST returns 202 and spool endpoints work; DB back -> once."""
    op, _ = await make_user("OPERATOR")
    h3 = sorted(grid.h3_to_id)[0]
    engine = create_async_engine("postgresql+asyncpg://x:x@127.0.0.1:1/x", poolclass=NullPool)
    override_sessionmaker(async_sessionmaker(engine))
    try:
        payload = rain_payload(h3)
        r = await api.post(f"{B}/ingestion/RAINFALL", json=payload, headers=op)
        assert r.status_code == 202
        assert (await api.post(f"{B}/ingestion/RAINFALL", json=payload, headers=op)
                ).json()["data"]["duplicate"] is True
        health = await api.get(f"{B}/offline/health", headers=op)
        assert health.status_code == 200 and health.json()["data"]["counts"]["PENDING"] == 1
        # endpoints that need the database fail cleanly instead of crashing
        down = await api.get(f"{B}/dashboard/summary", headers=op)
        assert down.status_code == 503 and down.json()["error"]["code"] == "DATABASE_UNAVAILABLE"

        async def broken_handler(*_):
            grid_ = await api.rt.get_grid()  # raises: cannot reach PostgreSQL
            return grid_

        worker = SpoolWorker(api.rt.spool, broken_handler)
        await worker.run_once()
        assert api.rt.spool.list()[0].state == "FAILED"
    finally:
        override_sessionmaker(sessions)
        await engine.dispose()

    later = datetime.now(UTC) + timedelta(hours=1)
    worker = SpoolWorker(api.rt.spool, make_db_handler(sessions, grid, api.rt.queue))
    assert (await worker.run_once(later))["processed"] == 1
    events = (await api.get(f"{B}/ingestion/events", headers=op)).json()
    assert events["meta"]["total"] == 1


async def test_background_loops_turn_a_post_into_a_risk_update(api, make_user, monkeypatch):
    """End to end: POST -> spool -> worker -> ingest -> recalculation -> event on the bus."""
    import asyncio

    op, _ = await make_user("OPERATOR")
    s = api.rt.settings
    monkeypatch.setattr(s, "spool_poll_seconds", 0.05)
    monkeypatch.setattr(s, "recalc_debounce_seconds", 0.05)
    h3 = sorted((await api.rt.get_grid()).h3_to_id)[0]
    api.rt.start_background()
    assert (await api.post(f"{B}/ingestion/RAINFALL", json=rain_payload(h3), headers=op)
            ).status_code == 202
    for _ in range(100):
        if any(e.type == "risk_update" for e in api.rt.bus._buffer):
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError("no risk_update event within 10 s")
    detail = (await api.get(f"{B}/grids/{h3}", headers=op)).json()["data"]
    assert detail["risk"]["category"] != "NO_DATA"
    await api.rt.stop_background()


async def test_source_health_event_lists_each_source(api, sessions, grid):
    await seed(sessions, grid)
    await api.rt.publish_source_health()
    event = next(e for e in api.rt.bus._buffer if e.type == "source_health")
    assert event.data["unhealthy"] == 0
    assert event.data["sources"][0]["key"] == "demo" and event.data["sources"][0]["status"] == "OK"


async def test_metrics_report_ingestion_calculation_queues_and_freshness(
        api, make_user, sessions, grid):
    admin, _ = await make_user("ADMIN")
    h3 = sorted(grid.h3_to_id)[0]
    api.rt.spool.enqueue("RAINFALL", rain_payload(h3), datetime.now(UTC))  # waiting in the queue
    await seed(sessions, grid)
    await api.post(f"{B}/risk/recalculate", headers=admin)

    m = (await api.get(f"{B}/system/metrics", headers=admin)).json()["data"]
    assert m["ingestion"]["by_status"]["ACCEPTED"] == 3
    assert m["ingestion"]["by_category"]["RAINFALL"] == {"ACCEPTED": 1}
    assert m["risk_calculation"]["runs"] == 1 and m["risk_calculation"]["last_ms"] > 0
    assert m["risk_calculation"]["average_ms"] > 0
    assert m["queues"]["spool_backlog"] == 1 and m["queues"]["recalculation_pending_cells"] == 0
    assert m["data_freshness"][0]["key"] == "demo" and m["data_freshness"][0]["status"] == "OK"
    assert m["since_start_seconds"] >= 0


async def test_readiness_reports_a_broken_spool(api, monkeypatch):
    def broken(_now):
        raise OSError("disk full")

    monkeypatch.setattr(api.rt.spool, "health", broken)
    r = await api.get(f"{B}/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["spool"] == "error: OSError"
    assert r.json()["status"] == "degraded"
