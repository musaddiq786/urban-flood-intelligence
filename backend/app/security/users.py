"""User and role storage helpers, and the dev-admin seed."""
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Role, User
from app.security.deps import ROLE_LEVEL
from app.security.passwords import MIN_PASSWORD_LENGTH, hash_password

ROLES = tuple(ROLE_LEVEL)  # VIEWER, OPERATOR, ADMIN
DEV_ADMIN_EMAIL = "admin@example.com"  # .local and .test are rejected by the email validator


async def ensure_roles(session: AsyncSession) -> dict[str, Role]:
    """Create the three roles if missing. Safe to call repeatedly."""
    existing = {r.name: r for r in (await session.execute(select(Role))).scalars()}
    for name in ROLES:
        if name not in existing:
            role = Role(name=name)
            session.add(role)
            existing[name] = role
    await session.flush()
    return existing


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AppError(422, "WEAK_PASSWORD",
                       f"Password must be at least {MIN_PASSWORD_LENGTH} characters")


async def create_user(session: AsyncSession, email: str, full_name: str, password: str,
                      role: str, language: str = "en") -> User:
    if role not in ROLES:
        raise AppError(422, "INVALID_ROLE", f"Role must be one of {list(ROLES)}")
    check_password_policy(password)
    email = email.strip().lower()
    if (await session.execute(select(User.id).where(User.email == email))).first():
        raise AppError(409, "EMAIL_EXISTS", "A user with this email already exists")
    roles = await ensure_roles(session)
    user = User(email=email, full_name=full_name.strip(), password_hash=hash_password(password),
                preferred_language=language, roles=[roles[role]])
    session.add(user)
    await session.flush()
    return user


async def set_role(session: AsyncSession, user: User, role: str) -> None:
    if role not in ROLES:
        raise AppError(422, "INVALID_ROLE", f"Role must be one of {list(ROLES)}")
    roles = await ensure_roles(session)
    user.roles = [roles[role]]
    await session.flush()


async def bootstrap_admin(session: AsyncSession, email: str, password: str,
                          full_name: str = "Administrator") -> tuple[User | None, bool]:
    """Create the first administrator. Allowed in every mode, but only while no admin exists.

    Returns (user, created). When an admin already exists nothing is changed and
    (None, False) is returned, so running this on every start is harmless. The password is
    validated by the normal password policy and is never logged or returned.
    """
    await ensure_roles(session)
    existing = (await session.execute(
        select(User.id).join(User.roles).where(Role.name == "ADMIN").limit(1))).first()
    if existing is not None:
        return None, False
    user = await create_user(session, email, full_name, password, "ADMIN")
    return user, True


async def seed_dev_admin(session: AsyncSession, settings: Settings, email: str = DEV_ADMIN_EMAIL,
                         password: str | None = None) -> tuple[User, bool, str | None]:
    """Create a development admin. Refuses outside demo mode / in production.

    Returns (user, created, generated_password). The password is generated (and returned once)
    when none is given. An existing user is left untouched (created=False).
    """
    if settings.app_env == "production" or not settings.is_demo:
        raise RuntimeError("Refusing to seed a dev admin: only allowed with APP_ENV!=production "
                           "and APP_MODE=demo.")
    await ensure_roles(session)
    existing = (await session.execute(select(User).where(User.email == email.lower()))
                ).scalar_one_or_none()
    if existing is not None:
        return existing, False, None
    generated = None
    if password is None:
        password = generated = secrets.token_urlsafe(15)
    user = await create_user(session, email, "Development Admin", password, "ADMIN")
    return user, True, generated
