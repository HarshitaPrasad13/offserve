from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def create_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url, pool_pre_ping=True)


class AuditedSession(AsyncSession):
    """A session that writes the request's audit entry in the same transaction as the action,
    just before it commits, so an action is never saved without its entry."""

    async def commit(self) -> None:
        # Imported here: the audit module needs Base from this one.
        from controlplane.core.audit import write_pending_with_action

        pending = await write_pending_with_action(self)
        await super().commit()
        if pending is not None:
            pending.written = True


def create_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, class_=AuditedSession)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        # Where this request's audit entry is kept (set by the permission check).
        session.info["audit_scope"] = request.scope
        yield session
