"""Audit trail: who did what, from where. Never store secrets in `detail`."""
from datetime import UTC, datetime

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clientip import client_ip as _client_ip
from app.core.config import get_settings
from app.core.logging import redact, request_id_var
from app.models import AuditLog, User

_SECRET_KEYS = ("password", "token", "secret", "authorization")


def _scrub(detail: dict | None) -> dict | None:
    if detail is None:
        return None
    return {k: ("***" if any(s in k.lower() for s in _SECRET_KEYS) else
                redact(v) if isinstance(v, str) else v) for k, v in detail.items()}


def client_ip(request: Request | None) -> str | None:
    # Only proxy-appended X-Forwarded-For entries are used (see app.core.clientip).
    return _client_ip(request, get_settings().trusted_proxy_hops)


def audit(session: AsyncSession, request: Request | None, action: str,
          actor: User | None = None, entity: str | None = None,
          entity_id: str | int | None = None, detail: dict | None = None,
          actor_email: str | None = None) -> None:
    """Add an audit row to the caller's transaction (commits with the change itself)."""
    session.add(AuditLog(
        actor_id=actor.id if actor else None,
        actor_email=(actor.email if actor else actor_email),
        action=action, entity=entity, entity_id=None if entity_id is None else str(entity_id),
        detail=_scrub(detail), ip=client_ip(request), request_id=request_id_var.get(),
        at=datetime.now(UTC)))
