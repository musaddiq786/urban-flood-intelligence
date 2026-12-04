async def test_liveness_is_public_and_has_request_id(client):
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers["x-request-id"]


async def test_request_id_is_echoed(client):
    r = await client.get("/api/v1/health", headers={"X-Request-ID": "abc123"})
    assert r.headers["x-request-id"] == "abc123"


async def test_unknown_route_uses_error_schema(client):
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    body = r.json()["error"]
    assert body["code"] == "HTTP_ERROR" and "request_id" in body


async def test_readiness_reports_each_dependency(client):
    r = await client.get("/api/v1/health/ready")
    assert set(r.json()["checks"]) == {"database", "redis", "spool"}
    assert r.json()["checks"]["spool"] == "ok"
