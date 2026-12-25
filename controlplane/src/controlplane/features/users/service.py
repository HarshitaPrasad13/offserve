import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.core.audit import annotate
from controlplane.core.permissions import Role
from controlplane.core.security import hash_token
from controlplane.features.teams import service as teams
from controlplane.features.users import errors
from controlplane.features.users.models import User, UserSession
from controlplane.features.users.passwords import LoginLimiter, Passwords

SESSION_LIFETIME = timedelta(hours=12)
# Held while counting admins and acting on the count, so two requests cannot both pass.
_ADMIN_LOCK = text("SELECT pg_advisory_xact_lock(hashtext('offserve.admins'))")


async def create_first_admin(session: AsyncSession, username: str, password_hash: str) -> User:
    await session.execute(_ADMIN_LOCK)
    if await session.scalar(select(func.count(User.id))):
        raise errors.AlreadyInitialised
    return await _insert(session, username, Role.ADMIN, None, password_hash)


async def create_user(
    session: AsyncSession, username: str, role: Role, team_name: str | None, password_hash: str
) -> User:
    team_id = None
    if team_name is not None:
        team = await teams.get_team(session, team_name)
        if team is None:
            raise errors.TeamNotFound(team_name)
        team_id = team.id
    return await _insert(session, username, role, team_id, password_hash)


async def _insert(
    session: AsyncSession,
    username: str,
    role: Role,
    team_id: uuid.UUID | None,
    password_hash: str,
) -> User:
    created = await session.scalar(
        insert(User)
        .values(
            id=uuid.uuid4(),
            username=username,
            role=role.value,
            team_id=team_id,
            password_hash=password_hash,
        )
        .on_conflict_do_nothing(index_elements=[User.username])
        .returning(User.id)
    )
    if created is None:
        raise errors.UserExists(username)
    await session.commit()
    return await get_user(session, username)


async def get_user(session: AsyncSession, username: str, *, lock: bool = False) -> User:
    query = select(User).where(User.username == username)
    if lock:
        query = query.with_for_update(of=User).execution_options(populate_existing=True)
    user = (await session.execute(query)).scalar_one_or_none()
    if user is None:
        raise errors.UserNotFound(username)
    return user


async def list_users(session: AsyncSession) -> list[User]:
    return list((await session.execute(select(User).order_by(User.username))).scalars())


async def login(
    session: AsyncSession,
    limiter: LoginLimiter,
    passwords: Passwords,
    username: str,
    password: str,
    now: datetime,
) -> tuple[User, str, datetime]:
    """Returns the user, a new token (shown once, only its hash is kept) and its end time."""
    user = (
        await session.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()
    if user is not None:
        annotate(session, username=user.username, role=user.role, target=user.username)
    limiter.begin(username, now)
    checked_hash = user.password_hash if user else None
    if not await passwords.matches(checked_hash, password):
        raise errors.WrongLogin
    # Checking took a moment: the user may have been disabled or given a new password since.
    user = await get_user(session, username, lock=True)
    if user.disabled_at is not None or user.password_hash != checked_hash:
        raise errors.WrongLogin
    limiter.succeeded(username)

    token = secrets.token_urlsafe(32)
    expires_at = now + SESSION_LIFETIME
    await session.execute(delete(UserSession).where(UserSession.expires_at <= now))
    session.add(UserSession(user_id=user.id, token_hash=hash_token(token), expires_at=expires_at))
    await session.commit()
    return user, token, expires_at


async def logout(session: AsyncSession, session_id: uuid.UUID) -> None:
    await session.execute(delete(UserSession).where(UserSession.id == session_id))
    await session.commit()


async def _end_sessions(session: AsyncSession, user: User, keep: uuid.UUID | None = None) -> None:
    ended = delete(UserSession).where(UserSession.user_id == user.id)
    if keep is not None:
        ended = ended.where(UserSession.id != keep)
    await session.execute(ended)


async def disable(session: AsyncSession, username: str, now: datetime) -> User:
    """Disabling again keeps the first time."""
    await session.execute(_ADMIN_LOCK)
    user = await get_user(session, username, lock=True)
    if user.disabled_at is None:
        if user.role == Role.ADMIN:
            active = await session.scalar(
                select(func.count(User.id)).where(
                    User.role == Role.ADMIN.value, User.disabled_at.is_(None)
                )
            )
            if active <= 1:
                raise errors.LastAdmin(username)
        user.disabled_at = now
    await _end_sessions(session, user)
    await session.commit()
    return user


async def enable(session: AsyncSession, username: str) -> User:
    user = await get_user(session, username, lock=True)
    user.disabled_at = None
    await session.commit()
    return user


async def set_password(
    session: AsyncSession,
    username: str,
    password_hash: str,
    *,
    keep_session: uuid.UUID | None = None,
    active_admin_only: bool = False,
) -> User:
    """Change the password and end the user's sessions, except `keep_session`."""
    user = await get_user(session, username, lock=True)
    if active_admin_only and (user.role != Role.ADMIN or user.disabled_at is not None):
        raise errors.NotAnActiveAdmin(username)
    await session.execute(
        update(User).where(User.id == user.id).values(password_hash=password_hash)
    )
    await _end_sessions(session, user, keep=keep_session)
    await session.commit()
    return user
