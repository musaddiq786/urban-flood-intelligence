"""/users: admin-only user management."""
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import PageParams, envelope, page_params, paginate
from app.api.v1.auth import LANGUAGES, user_out
from app.core.db import get_session
from app.core.errors import AppError
from app.models import Role, User, UserRole
from app.security.deps import admin
from app.security.passwords import hash_password
from app.security.tokens import revoke_all_for_user
from app.security.users import check_password_policy, set_role
from app.services.audit import audit

router = APIRouter(prefix="/users", tags=["users"])


class UserPatch(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    full_name: str | None = Field(None, min_length=1, max_length=120)
    preferred_language: str | None = None
    new_password: str | None = Field(None, max_length=256)


@router.get("")
async def list_users(role: str | None = None, is_active: bool | None = None,
                     q: str | None = Query(None, max_length=100),
                     params: PageParams = Depends(page_params),
                     _: User = Depends(admin), session: AsyncSession = Depends(get_session)):
    stmt = select(User)
    if role:
        stmt = stmt.where(User.id.in_(select(UserRole.user_id).join(
            Role, Role.id == UserRole.role_id).where(Role.name == role.upper())))
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(User.email.ilike(like) | User.full_name.ilike(like))
    rows, meta = await paginate(
        session, stmt, params,
        {"email": User.email, "full_name": User.full_name, "created_at": User.created_at},
        [User.id])
    return envelope([user_out(r[0]) for r in rows], meta)


@router.patch("/{user_id}")
async def update_user(user_id: int, body: UserPatch, request: Request,
                      actor: User = Depends(admin), session: AsyncSession = Depends(get_session)):
    user = (await session.execute(select(User).where(User.id == user_id).with_for_update())
            ).scalar_one_or_none()
    if user is None:
        raise AppError(404, "USER_NOT_FOUND", f"User {user_id} does not exist")
    changes: dict = {}
    if user.id == actor.id and (body.is_active is False
                                or (body.role is not None and body.role != "ADMIN")):
        raise AppError(409, "SELF_LOCKOUT", "You cannot disable or demote your own account")
    if body.role is not None:
        await set_role(session, user, body.role)
        changes["role"] = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
        changes["is_active"] = body.is_active
        if not body.is_active:
            await revoke_all_for_user(session, user.id, datetime.now(UTC))
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
        changes["full_name"] = user.full_name
    if body.preferred_language is not None:
        if body.preferred_language not in LANGUAGES:
            raise AppError(422, "INVALID_LANGUAGE", f"Language must be one of {list(LANGUAGES)}")
        user.preferred_language = body.preferred_language
    if body.new_password is not None:
        check_password_policy(body.new_password)
        user.password_hash = hash_password(body.new_password)
        await revoke_all_for_user(session, user.id, datetime.now(UTC))
        changes["credentials_changed"] = True
    audit(session, request, "user.update", actor=actor, entity="user", entity_id=user.id,
          detail=changes)
    await session.commit()
    return envelope(user_out(user))
