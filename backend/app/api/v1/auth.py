"""/auth: login, refresh (rotating), logout, me, register."""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import envelope
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.models import User
from app.security.deps import ROLE_LEVEL, current_user, user_level
from app.security.passwords import hash_password, needs_rehash, verify_password
from app.security.tokens import ACCESS, decode_token, issue_pair, revoke_refresh_token, rotate
from app.security.users import create_user
from app.services.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)
LANGUAGES = ("en", "mr")


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)


class RefreshIn(BaseModel):
    refresh_token: str = Field(max_length=2048)


class RegisterIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(max_length=256)
    role: str = "VIEWER"
    preferred_language: str = "en"


class ProfileIn(BaseModel):
    preferred_language: str | None = None
    full_name: str | None = Field(None, min_length=1, max_length=120)


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "full_name": u.full_name,
            "roles": sorted(r.name for r in u.roles), "is_active": u.is_active,
            "preferred_language": u.preferred_language,
            "created_at": u.created_at.isoformat() if u.created_at else None}


def _tokens(pair) -> dict:
    return {"access_token": pair.access_token, "refresh_token": pair.refresh_token,
            "token_type": "bearer", "expires_in": pair.expires_in}


@router.post("/login")
async def login(body: LoginIn, request: Request, session: AsyncSession = Depends(get_session)):
    settings, now = get_settings(), datetime.now(UTC)
    email = body.email.lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    ok = verify_password(body.password, user.password_hash if user else None)
    if not (ok and user and user.is_active):
        # Same answer for unknown email, wrong password and disabled account.
        audit(session, request, "auth.login_failed", actor_email=email)
        await session.commit()
        raise AppError(401, "INVALID_CREDENTIALS", "Incorrect email or password")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    pair = await issue_pair(session, settings, user, now)
    audit(session, request, "auth.login", actor=user)
    await session.commit()
    return envelope({**_tokens(pair), "user": user_out(user)})


@router.post("/refresh")
async def refresh(body: RefreshIn, request: Request,
                  session: AsyncSession = Depends(get_session)):
    user, pair = await rotate(session, get_settings(), body.refresh_token, datetime.now(UTC))
    audit(session, request, "auth.refresh", actor=user)
    await session.commit()
    return envelope({**_tokens(pair), "user": user_out(user)})


@router.post("/logout")
async def logout(body: RefreshIn, request: Request,
                 session: AsyncSession = Depends(get_session)):
    await revoke_refresh_token(session, get_settings(), body.refresh_token, datetime.now(UTC))
    audit(session, request, "auth.logout")
    await session.commit()
    return envelope({"logged_out": True})


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return envelope(user_out(user))


@router.patch("/me")
async def update_me(body: ProfileIn, request: Request, user: User = Depends(current_user),
                    session: AsyncSession = Depends(get_session)):
    if body.preferred_language is not None:
        if body.preferred_language not in LANGUAGES:
            raise AppError(422, "INVALID_LANGUAGE", f"Language must be one of {list(LANGUAGES)}")
        user.preferred_language = body.preferred_language
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    audit(session, request, "auth.profile_update", actor=user, entity="user", entity_id=user.id)
    await session.commit()
    return envelope(user_out(user))


@router.post("/register", status_code=201)
async def register(body: RegisterIn, request: Request,
                   creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                   session: AsyncSession = Depends(get_session)):
    """Admin creates users. Anonymous self-registration (VIEWER only) exists only when
    ALLOW_SELF_REGISTRATION=true and the app is not in production."""
    settings = get_settings()
    actor: User | None = None
    role = body.role
    if creds is not None:
        claims = decode_token(settings, creds.credentials, ACCESS)
        actor = (await session.execute(select(User).where(User.id == int(claims["sub"])))
                 ).scalar_one_or_none()
        if actor is None or not actor.is_active:
            raise AppError(401, "NOT_AUTHENTICATED", "Account not found or disabled")
        if user_level(actor) < ROLE_LEVEL["ADMIN"]:
            raise AppError(403, "FORBIDDEN", "ADMIN role required")
    else:
        if not settings.allow_self_registration or settings.app_env == "production":
            raise AppError(401, "NOT_AUTHENTICATED", "Authentication required")
        role = "VIEWER"
    if body.preferred_language not in LANGUAGES:
        raise AppError(422, "INVALID_LANGUAGE", f"Language must be one of {list(LANGUAGES)}")
    user = await create_user(session, body.email, body.full_name, body.password, role,
                             body.preferred_language)
    audit(session, request, "user.create", actor=actor, entity="user", entity_id=user.id,
          detail={"email": user.email, "role": role, "self_registered": actor is None})
    await session.commit()
    return envelope(user_out(user))
