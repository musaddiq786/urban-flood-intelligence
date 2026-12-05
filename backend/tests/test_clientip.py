"""Client address for rate limits and the audit log: X-Forwarded-For must not be spoofable."""
import pytest
from starlette.requests import Request

from app.core.clientip import client_ip, client_ip_from
from app.core.config import Settings
from app.core.ratelimit import RateLimiter
from app.services import audit

PEER = "10.1.2.3"  # the proxy's own address, as the API sees the connection


def make_request(peer: str | None, *forwarded: str) -> Request:
    headers = [(b"x-forwarded-for", v.encode()) for v in forwarded]
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers,
                    "client": (peer, 1234) if peer else None})


# ---------------------------------------------------------------- pure rule
def test_zero_hops_ignores_the_header_completely():
    assert client_ip_from(PEER, ["6.6.6.6"], 0) == PEER


def test_one_hop_takes_the_address_the_proxy_appended():
    assert client_ip_from(PEER, ["203.0.113.7"], 1) == "203.0.113.7"


def test_client_supplied_entries_on_the_left_are_ignored():
    # The client sent "X-Forwarded-For: 6.6.6.6"; the proxy appended the real address.
    assert client_ip_from(PEER, ["6.6.6.6, 203.0.113.7"], 1) == "203.0.113.7"
    assert client_ip_from(PEER, ["1.1.1.1, 6.6.6.6, 203.0.113.7, 198.51.100.9"], 2) \
        == "203.0.113.7"


def test_repeated_headers_are_read_as_one_list_in_order():
    assert client_ip_from(PEER, ["6.6.6.6", "203.0.113.7"], 1) == "203.0.113.7"


@pytest.mark.parametrize("headers", [[], [""], [" , "]])
def test_missing_header_falls_back_to_the_connection(headers):
    assert client_ip_from(PEER, headers, 1) == PEER


def test_fewer_entries_than_trusted_proxies_falls_back_to_the_connection():
    # It did not come through every proxy we expect, so even the right-most entry is not ours.
    assert client_ip_from(PEER, ["6.6.6.6"], 2) == PEER


@pytest.mark.parametrize("junk", ["not-an-ip", "6.6.6.6:80", "<script>", "999.1.1.1"])
def test_an_invalid_trusted_entry_falls_back_to_the_connection(junk):
    assert client_ip_from(PEER, [f"1.1.1.1, {junk}"], 1) == PEER


def test_ipv6_is_accepted_and_normalised():
    assert client_ip_from(PEER, ["2001:DB8::0:1"], 1) == "2001:db8::1"


def test_no_connection_and_no_header_is_none():
    assert client_ip(make_request(None), 1) is None
    assert client_ip(None, 1) is None


def test_setting_defaults_to_zero_and_is_bounded(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    assert Settings(jwt_secret="x" * 32).trusted_proxy_hops == 0
    assert Settings(jwt_secret="x" * 32, trusted_proxy_hops=1).trusted_proxy_hops == 1
    with pytest.raises(ValueError):
        Settings(jwt_secret="x" * 32, trusted_proxy_hops=-1)


def test_audit_log_uses_the_same_rule(monkeypatch):
    settings = Settings(jwt_secret="x" * 32, trusted_proxy_hops=1)
    monkeypatch.setattr(audit, "get_settings", lambda: settings)
    assert audit.client_ip(make_request(PEER, "6.6.6.6, 203.0.113.7")) == "203.0.113.7"
    monkeypatch.setattr(audit, "get_settings", lambda: Settings(jwt_secret="x" * 32))
    assert audit.client_ip(make_request(PEER, "6.6.6.6, 203.0.113.7")) == PEER


# ---------------------------------------------------------------- through the middleware
async def _codes(api, forwarded_values):
    out = []
    for xff in forwarded_values:
        r = await api.get("/api/v1/auth/me", headers={"X-Forwarded-For": xff})
        out.append(r.status_code)
    return out


async def test_forged_header_does_not_escape_the_rate_limit(api, monkeypatch):
    monkeypatch.setattr(api.rt.settings, "trusted_proxy_hops", 1)
    api.rt.limiter = RateLimiter(2)
    # Same real client (right-most, added by the proxy); a new forged value on every request.
    codes = await _codes(api, [f"6.6.6.{i}, 203.0.113.7" for i in range(3)])
    assert codes[:2] == [401, 401] and codes[2] == 429


async def test_different_real_clients_get_separate_limits(api, monkeypatch):
    monkeypatch.setattr(api.rt.settings, "trusted_proxy_hops", 1)
    api.rt.limiter = RateLimiter(1)
    codes = await _codes(api, ["203.0.113.7", "203.0.113.8"])
    assert codes == [401, 401]


async def test_without_trusted_hops_the_header_is_ignored(api, monkeypatch):
    monkeypatch.setattr(api.rt.settings, "trusted_proxy_hops", 0)
    api.rt.limiter = RateLimiter(1)
    codes = await _codes(api, ["203.0.113.7", "203.0.113.8"])  # both are the same connection
    assert codes == [401, 429]
