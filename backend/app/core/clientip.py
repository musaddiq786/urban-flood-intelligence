"""Client address for rate limiting and the audit log, without trusting client-set headers.

X-Forwarded-For is a list that every proxy appends to, so only the right-most entries (the ones
added by proxies we run behind) can be trusted. A client can put anything to the left. With
`trusted_proxy_hops = N`, the client is the N-th entry from the right. If the header has fewer
entries than that, it did not pass through all expected proxies and is ignored.
"""
import ipaddress

from starlette.requests import Request


def _valid_ip(value: str) -> str | None:
    value = value.strip()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def client_ip_from(peer: str | None, forwarded_for: list[str], trusted_hops: int) -> str | None:
    """Pure function behind client_ip(); `forwarded_for` holds every X-Forwarded-For header."""
    if trusted_hops > 0:
        hops = [h.strip() for value in forwarded_for for h in value.split(",") if h.strip()]
        if len(hops) >= trusted_hops:
            ip = _valid_ip(hops[-trusted_hops])
            if ip is not None:
                return ip
    return peer


def client_ip(request: Request | None, trusted_hops: int) -> str | None:
    if request is None:
        return None
    peer = request.client.host if request.client else None
    return client_ip_from(peer, request.headers.getlist("x-forwarded-for"), trusted_hops)
