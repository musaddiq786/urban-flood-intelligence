"""R6.4 access matrix: every protected endpoint against every role."""
import pytest

B = "/api/v1"
# (method, path, minimum role, json body)
ENDPOINTS = [
    ("GET", "/auth/me", "VIEWER", None),
    ("GET", "/dashboard/summary", "VIEWER", None),
    ("GET", "/grids", "VIEWER", None),
    ("GET", "/grids/geojson", "VIEWER", None),
    ("GET", "/risk/latest", "VIEWER", None),
    ("GET", "/alerts", "VIEWER", None),
    ("GET", "/config/model", "VIEWER", None),
    ("GET", "/config/model/history", "VIEWER", None),
    ("GET", "/config/thresholds", "VIEWER", None),
    ("GET", "/config/city", "VIEWER", None),
    ("GET", "/health/data-sources", "VIEWER", None),
    ("GET", "/system/info", "VIEWER", None),
    ("GET", "/offline/health", "VIEWER", None),
    ("GET", "/offline/records", "VIEWER", None),
    ("GET", "/ingestion/events", "VIEWER", None),
    ("POST", "/risk/recalculate", "OPERATOR", None),
    ("POST", "/ingestion/RAINFALL", "OPERATOR", {}),
    ("PATCH", "/alerts/999", "OPERATOR", {"note": "x"}),
    ("POST", "/offline/records/none/retry", "OPERATOR", None),
    ("PUT", "/config/model", "ADMIN", {"weights": {}}),
    ("PUT", "/config/thresholds", "ADMIN", {"low_max": 99}),
    ("GET", "/users", "ADMIN", None),
    ("PATCH", "/users/99999", "ADMIN", {"full_name": "x"}),
    ("GET", "/system/audit-logs", "ADMIN", None),
    ("GET", "/system/metrics", "ADMIN", None),
]
LEVEL = {"VIEWER": 1, "OPERATOR": 2, "ADMIN": 3}


@pytest.mark.parametrize("method,path,minimum,body", ENDPOINTS,
                         ids=[f"{m} {p}" for m, p, *_ in ENDPOINTS])
async def test_matrix(api, make_user, method, path, minimum, body):
    for role in LEVEL:
        headers, _ = await make_user(role, f"{role.lower()}@example.com")
        r = await api.request(method, B + path, json=body, headers=headers)
        if LEVEL[role] < LEVEL[minimum]:
            assert r.status_code == 403, f"{role} should be refused {method} {path}"
            assert r.json()["error"]["code"] == "FORBIDDEN"
        else:
            assert r.status_code not in (401, 403), f"{role} refused {method} {path}"
    anon = await api.request(method, B + path, json=body)
    assert anon.status_code == 401
    assert anon.json()["error"]["request_id"]


async def test_stream_needs_a_token(api):
    assert (await api.get(f"{B}/stream/risk")).status_code == 401


async def test_public_endpoints_need_no_token(api):
    assert (await api.get(f"{B}/health")).status_code == 200
    assert (await api.get(f"{B}/health/ready")).status_code in (200, 503)
    assert (await api.get("/docs")).status_code == 200
    assert (await api.get("/openapi.json")).status_code == 200
