"""Authentication and role checks as FastAPI dependencies.

Roles are ordered: ADMIN can do everything an OPERATOR can, and OPERATOR everything a VIEWER can.
"""
import asyncio

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session, get_sessionmaker
from app.core.errors import AppError
from app.models import User
from app.security.tokens import ACCESS, decode_token

ROLE_LEVEL = {"VIEWER": 1, "OPERATOR": 2, "ADMIN": 3}
_bearer = HTTPBearer(auto_error=False, description="JWT access token")


def user_level(user: User) -> int:
    return max((ROLE_LEVEL.get(r.name, 0) for r in user.roles), default=0)


async def current_user(request: Request,
                       creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                       session: AsyncSession = Depends(get_session)) -> User:
    if creds is None:
        raise AppError(401, "NOT_AUTHENTICATED", "Authentication required")
    claims = decode_token(get_settings(), creds.credentials, ACCESS)
    user = (await session.execute(select(User).where(User.id == int(claims["sub"])))
            ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppError(401, "NOT_AUTHENTICATED", "Account not found or disabled")
    request.state.user = user
    return user


def require_role(minimum: str):
    """Dependency factory: `Depends(require_role("OPERATOR"))`."""
    needed = ROLE_LEVEL[minimum]

    async def check(user: User = Depends(current_user)) -> User:
        if user_level(user) < needed:
            raise AppError(403, "FORBIDDEN", f"{minimum} role required")
        return user

    return check


viewer = require_role("VIEWER")
operator = require_role("OPERATOR")
admin = require_role("ADMIN")


def require_role_resilient(minimum: str):
    """Like require_role, but keeps working when PostgreSQL is down. Returns the user id.

    Normally the database decides (role, active flag). If it cannot be reached, fall back to the
    roles inside the signed, short-lived access token so records can still be accepted into the
    offline spool and the spool can still be inspected. Trade-off: for at most one access-token
    lifetime, a user disabled during an outage keeps these (spool-only) permissions.
    """
    needed = ROLE_LEVEL[minimum]

    async def check(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> int:
        if creds is None:
            raise AppError(401, "NOT_AUTHENTICATED", "Authentication required")
        claims = decode_token(get_settings(), creds.credentials, ACCESS)
        try:
            async with get_sessionmaker()() as session:
                user = await asyncio.wait_for(session.scalar(
                    select(User).where(User.id == int(claims["sub"]))), timeout=3)
        except (OperationalError, InterfaceError, OSError, TimeoutError):
            level = max((ROLE_LEVEL.get(r, 0) for r in claims.get("roles", [])), default=0)
        else:
            if user is None or not user.is_active:
                raise AppError(401, "NOT_AUTHENTICATED", "Account not found or disabled")
            level = user_level(user)
        if level < needed:
            raise AppError(403, "FORBIDDEN", f"{minimum} role required")
        return int(claims["sub"])

    return check


viewer_resilient = require_role_resilient("VIEWER")
operator_resilient = require_role_resilient("OPERATOR")
