"""Hashing, JWT, login/refresh/logout, registration, rate limiting, audit."""
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select

from app.core.config import get_settings
from app.models import AuditLog, RefreshToken
from app.security.passwords import hash_password, verify_password
from app.security.tokens import create_access_token, decode_token

PASSWORD = "correct-horse-battery"  # same as conftest.make_user
LOGIN = "/api/v1/auth/login"


# ---------------- unit ----------------
def test_passwords_use_argon2id_and_verify():
    h = hash_password("a-long-password")
    assert h.startswith("$argon2id$") and "a-long-password" not in h
    assert verify_password("a-long-password", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)
    assert not verify_password("not-a-real-password", None)  # the dummy hash never matches
    assert not verify_password("x", "garbage-hash")


def test_token_checks_type_expiry_and_signature():
    s = get_settings()
    now = datetime.now(UTC)
    token = create_access_token(s, 7, now, ["ADMIN"])
    assert decode_token(s, token, "access")["sub"] == "7"
    for bad, code in [(token, "refresh"),
                      (create_access_token(s, 7, now - timedelta(hours=2), []), "access"),
                      (jwt.encode({"sub": "7"}, "other-secret" * 5, algorithm="HS256"), "access"),
                      ("not.a.jwt", "access")]:
        try:
            decode_token(s, bad, code)
        except Exception as exc:
            assert exc.status_code == 401
        else:
            raise AssertionError("token should have been rejected")


def test_unsigned_alg_none_token_is_rejected():
    s = get_settings()
    forged = jwt.encode({"sub": "1", "typ": "access", "jti": "x", "iat": 1, "exp": 9999999999},
                        key="", algorithm="none")
    try:
        decode_token(s, forged, "access")
    except Exception as exc:
        assert exc.status_code == 401
    else:
        raise AssertionError("alg=none accepted")


# ---------------- login ----------------
async def test_login_success_returns_tokens_and_user(api, make_user):
    _, user = await make_user("OPERATOR", "op@example.com")
    r = await api.post(LOGIN, json={"email": "OP@example.com", "password": PASSWORD})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["token_type"] == "bearer" and data["expires_in"] == 900
    assert data["user"]["roles"] == ["OPERATOR"] and "password_hash" not in data["user"]
    auth = {"Authorization": f"Bearer {data['access_token']}"}
    me = await api.get("/api/v1/auth/me", headers=auth)
    assert me.json()["data"]["email"] == "op@example.com"


async def test_wrong_password_and_unknown_email_look_identical(api, make_user):
    await make_user("VIEWER", "v@example.com")
    a = await api.post(LOGIN, json={"email": "v@example.com", "password": "wrong-password"})
    b = await api.post(LOGIN, json={"email": "nobody@example.com", "password": "wrong-password"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["code"] == b.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


async def test_disabled_account_cannot_log_in_or_use_old_token(api, make_user, sessions):
    headers, user = await make_user("VIEWER", "v@example.com")
    admin_headers, _ = await make_user("ADMIN")
    r = await api.patch(f"/api/v1/users/{user.id}", json={"is_active": False},
                        headers=admin_headers)
    assert r.status_code == 200
    assert (await api.get("/api/v1/auth/me", headers=headers)).status_code == 401
    assert (await api.post(LOGIN, json={"email": "v@example.com", "password": PASSWORD})
            ).status_code == 401


async def test_missing_or_bad_token_is_401_with_error_schema(api):
    r = await api.get("/api/v1/auth/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "NOT_AUTHENTICATED"
    r = await api.get("/api/v1/auth/me", headers={"Authorization": "Bearer junk"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_TOKEN"


async def test_expired_access_token_is_rejected(api, make_user):
    _, user = await make_user("ADMIN")
    old = create_access_token(get_settings(), user.id, datetime.now(UTC) - timedelta(hours=1), [])
    r = await api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_login_is_rate_limited(api, make_user):
    await make_user("VIEWER", "v@example.com")
    codes = []
    for _ in range(12):
        r = await api.post(LOGIN, json={"email": "v@example.com", "password": "wrong-password"})
        codes.append(r.status_code)
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
    assert r.headers["retry-after"] and r.json()["error"]["code"] == "RATE_LIMITED"


async def test_health_is_never_rate_limited(api):
    api.rt.limiter.limit = 1
    for _ in range(5):
        assert (await api.get("/api/v1/health")).status_code == 200
    assert (await api.get("/api/v1/auth/me")).status_code == 401
    assert (await api.get("/api/v1/auth/me")).status_code == 429


# ---------------- refresh rotation ----------------
async def login(api, email):
    r = await api.post(LOGIN, json={"email": email, "password": PASSWORD})
    return r.json()["data"]


async def test_refresh_rotates_and_old_token_stops_working(api, make_user):
    await make_user("VIEWER", "v@example.com")
    first = await login(api, "v@example.com")
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 200
    second = r.json()["data"]
    assert second["refresh_token"] != first["refresh_token"]
    again = await api.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert again.status_code == 401


async def test_reusing_a_rotated_token_revokes_the_whole_family(api, make_user):
    await make_user("VIEWER", "v@example.com")
    first = await login(api, "v@example.com")
    second = (await api.post("/api/v1/auth/refresh",
                             json={"refresh_token": first["refresh_token"]})).json()["data"]
    await api.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})  # replay
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert r.status_code == 401  # the legitimate newer token died with the theft response


async def test_logout_revokes_and_is_idempotent(api, make_user, sessions):
    await make_user("VIEWER", "v@example.com")
    tokens = await login(api, "v@example.com")
    for _ in range(2):
        assert (await api.post("/api/v1/auth/logout",
                               json={"refresh_token": tokens["refresh_token"]})).status_code == 200
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401
    async with sessions() as s:
        rows = (await s.execute(select(RefreshToken))).scalars().all()
        assert rows and all(t.revoked_at for t in rows)


async def test_access_token_cannot_be_used_as_refresh_token(api, make_user):
    await make_user("VIEWER", "v@example.com")
    tokens = await login(api, "v@example.com")
    r = await api.post("/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert r.status_code == 401
    r = await api.get("/api/v1/auth/me",
                      headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert r.status_code == 401


# ---------------- register / users ----------------
async def test_only_admin_can_register(api, make_user):
    body = {"email": "new@example.com", "full_name": "New", "password": PASSWORD,
            "role": "OPERATOR"}
    assert (await api.post("/api/v1/auth/register", json=body)).status_code == 401
    viewer, _ = await make_user("VIEWER")
    assert (await api.post("/api/v1/auth/register", json=body, headers=viewer)
            ).status_code == 403
    admin, _ = await make_user("ADMIN")
    r = await api.post("/api/v1/auth/register", json=body, headers=admin)
    assert r.status_code == 201 and r.json()["data"]["roles"] == ["OPERATOR"]
    assert (await api.post("/api/v1/auth/register", json=body, headers=admin)
            ).status_code == 409
    weak = await api.post("/api/v1/auth/register", headers=admin,
                          json={**body, "email": "w@example.com", "password": "short"})
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "WEAK_PASSWORD"
    bad_role = await api.post("/api/v1/auth/register", headers=admin,
                              json={**body, "email": "r@example.com", "role": "ROOT"})
    assert bad_role.status_code == 422


async def test_self_registration_is_off_by_default_and_viewer_only_when_on(api, monkeypatch):
    body = {"email": "me@example.com", "full_name": "Me", "password": PASSWORD, "role": "ADMIN"}
    assert (await api.post("/api/v1/auth/register", json=body)).status_code == 401
    monkeypatch.setattr(get_settings(), "allow_self_registration", True)
    r = await api.post("/api/v1/auth/register", json=body)
    assert r.status_code == 201 and r.json()["data"]["roles"] == ["VIEWER"]  # role was forced
    monkeypatch.setattr(get_settings(), "app_env", "production")
    assert (await api.post("/api/v1/auth/register",
                           json={**body, "email": "x@example.com"})).status_code == 401


async def test_admin_cannot_lock_themselves_out(api, make_user):
    headers, admin = await make_user("ADMIN")
    for body in ({"is_active": False}, {"role": "VIEWER"}):
        r = await api.patch(f"/api/v1/users/{admin.id}", json=body, headers=headers)
        assert r.status_code == 409 and r.json()["error"]["code"] == "SELF_LOCKOUT"


async def test_role_change_takes_effect_immediately(api, make_user):
    admin, _ = await make_user("ADMIN")
    op_headers, op = await make_user("OPERATOR", "op@example.com")
    assert (await api.post("/api/v1/risk/recalculate", headers=op_headers)).status_code == 200
    await api.patch(f"/api/v1/users/{op.id}", json={"role": "VIEWER"}, headers=admin)
    assert (await api.post("/api/v1/risk/recalculate", headers=op_headers)).status_code == 403


async def test_user_list_paginates_and_filters(api, make_user):
    admin, _ = await make_user("ADMIN")
    for i in range(3):
        await make_user("VIEWER", f"v{i}@example.com")
    r = await api.get("/api/v1/users?role=viewer&page_size=2&sort=email", headers=admin)
    body = r.json()
    assert [u["email"] for u in body["data"]] == ["v0@example.com", "v1@example.com"]
    assert body["meta"]["total"] == 3 and body["meta"]["total_pages"] == 2


async def test_auth_events_are_audited_without_secrets(api, make_user, sessions):
    await make_user("VIEWER", "v@example.com")
    await api.post(LOGIN, json={"email": "v@example.com", "password": "wrong-password"})
    await login(api, "v@example.com")
    async with sessions() as s:
        rows = (await s.execute(select(AuditLog).order_by(AuditLog.id))).scalars().all()
    actions = [r.action for r in rows]
    assert "auth.login_failed" in actions and "auth.login" in actions
    assert all(r.request_id and r.ip for r in rows)
    assert "wrong-password" not in repr([r.detail for r in rows]) and PASSWORD not in repr(rows)
