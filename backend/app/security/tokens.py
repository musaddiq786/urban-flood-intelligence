"""JWT access/refresh tokens. Refresh tokens rotate on every use and can be revoked.

Access tokens are short-lived and stateless. They carry only the user id; roles and the
active flag are read from the database on each request, so a role change or deactivation
takes effect immediately.

Refresh tokens are stored by `jti`. Using one marks it revoked and issues a new one. If an
already-revoked refresh token is presented again it was probably stolen, so every refresh
token of that user is revoked (reuse detection).
"""
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

import jwt
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import RefreshToken, User

ACCESS, REFRESH = "access", "refresh"


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int  # access token lifetime, seconds


def _encode(settings: Settings, claims: dict) -> str:
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters")
    return jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(settings: Settings, token: str, expected_type: str) -> dict:
    """Verify signature, expiry and token type. Raises 401 AppError on any problem."""
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm],
                            options={"require": ["exp", "iat", "sub", "jti", "typ"]})
    except jwt.ExpiredSignatureError:
        raise AppError(401, "TOKEN_EXPIRED", "Token has expired") from None
    except jwt.PyJWTError:
        raise AppError(401, "INVALID_TOKEN", "Token is invalid") from None
    if claims["typ"] != expected_type:
        raise AppError(401, "INVALID_TOKEN", "Token is invalid")
    return claims


def _claims(user_id: int, typ: str, now: datetime, lifetime: timedelta) -> dict:
    return {"sub": str(user_id), "typ": typ, "jti": uuid.uuid4().hex,
            "iat": int(now.timestamp()), "exp": int((now + lifetime).timestamp())}


def create_access_token(settings: Settings, user_id: int, now: datetime,
                        roles: list[str]) -> str:
    """`roles` is informational for normal requests (the database is authoritative). It is
    only trusted by the ingestion endpoint while PostgreSQL is unreachable (offline buffer)."""
    claims = _claims(user_id, ACCESS, now, timedelta(minutes=settings.access_token_minutes))
    claims["roles"] = sorted(roles)
    return _encode(settings, claims)


async def issue_pair(session: AsyncSession, settings: Settings, user: User,
                     now: datetime) -> TokenPair:
    lifetime = timedelta(days=settings.refresh_token_days)
    claims = _claims(user.id, REFRESH, now, lifetime)
    session.add(RefreshToken(user_id=user.id, jti=claims["jti"], expires_at=now + lifetime,
                             created_at=now))
    await session.flush()
    return TokenPair(create_access_token(settings, user.id, now, [r.name for r in user.roles]),
                     _encode(settings, claims), settings.access_token_minutes * 60)


async def revoke_all_for_user(session: AsyncSession, user_id: int, now: datetime) -> None:
    await session.execute(update(RefreshToken).where(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    ).values(revoked_at=now))


async def rotate(session: AsyncSession, settings: Settings, refresh_token: str,
                 now: datetime) -> tuple[User, TokenPair]:
    """Exchange a refresh token for a new pair. The old one stops working."""
    claims = decode_token(settings, refresh_token, REFRESH)
    user_id = int(claims["sub"])
    # Atomic claim: only one concurrent request can flip revoked_at from NULL.
    claimed = cast("CursorResult[Any]", await session.execute(
        update(RefreshToken).where(RefreshToken.jti == claims["jti"],
                                   RefreshToken.user_id == user_id,
                                   RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)))
    if claimed.rowcount != 1:
        known = (await session.execute(select(RefreshToken.id).where(
            RefreshToken.jti == claims["jti"]))).first()
        if known:  # a rotated/revoked token came back: assume theft
            await revoke_all_for_user(session, user_id, now)
            await session.commit()
        raise AppError(401, "INVALID_TOKEN", "Refresh token is no longer valid")
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise AppError(401, "INVALID_TOKEN", "Refresh token is no longer valid")
    return user, await issue_pair(session, settings, user, now)


async def revoke_refresh_token(session: AsyncSession, settings: Settings, refresh_token: str,
                               now: datetime) -> None:
    """Logout. Silent if the token is already unusable (logout is idempotent)."""
    try:
        claims = decode_token(settings, refresh_token, REFRESH)
    except AppError:
        return
    await session.execute(update(RefreshToken).where(
        RefreshToken.jti == claims["jti"], RefreshToken.revoked_at.is_(None)
    ).values(revoked_at=now))
