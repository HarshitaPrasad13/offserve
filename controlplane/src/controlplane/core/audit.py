"""The audit log: one entry per admin action, chained by hashes so a change shows.

Each entry's hash is the SHA-256 of the previous entry's hash followed by the entry's own
contents as JSON with sorted keys and no spaces (see `content`). The first entry follows 64
zeros. Anyone with the rows can check the chain again with this description alone.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, Text, insert, select, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from controlplane.core.db import Base

GENESIS = "0" * 64
# Where a request keeps its entry until it is written (see `Pending`).
SCOPE_KEY = "offserve.audit"
_LOCK = text("SELECT pg_advisory_xact_lock(hashtext('offserve.audit'))")
# Fields that may hold a secret are never stored, wherever they appear in a request.
_SECRET_WORDS = ("password", "token", "secret")
_SECRET_NAMES = {"key", "api_key"}


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    username: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)
    status: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB)
    prev_hash: Mapped[str] = mapped_column(Text)
    hash: Mapped[str] = mapped_column(Text)


@dataclass
class Entry:
    """What one entry says, before it is numbered and chained."""

    username: str
    role: str
    action: str
    target: str
    at: datetime
    details: dict[str, Any] = field(default_factory=dict)
    result: str = "ok"
    status: int | None = None


@dataclass
class Pending:
    """A request's entry, written once: with the action when it commits (result ok), or else
    by the audit middleware when the answer is known (failed or denied)."""

    entry: Entry
    ok_status: int | None
    written: bool = False


def without_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: without_secrets(v)
            for k, v in value.items()
            if not (
                str(k).lower() in _SECRET_NAMES
                or any(word in str(k).lower() for word in _SECRET_WORDS)
            )
        }
    if isinstance(value, list):
        return [without_secrets(v) for v in value]
    return value


def result_for(status: int) -> str:
    if status < 400:
        return "ok"
    return "denied" if status in (401, 403, 429) else "failed"


def content(entry_id: int, entry: Entry | AuditLog) -> str:
    return json.dumps(
        {
            "id": entry_id,
            "at": entry.at.astimezone(UTC).isoformat(timespec="microseconds"),
            "username": entry.username,
            "role": entry.role,
            "action": entry.action,
            "target": entry.target,
            "result": entry.result,
            "status": entry.status,
            "details": entry.details,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def chain_hash(prev_hash: str, entry_id: int, entry: Entry | AuditLog) -> str:
    return hashlib.sha256((prev_hash + content(entry_id, entry)).encode()).hexdigest()


async def append(session: AsyncSession, entry: Entry) -> None:
    """Add the entry inside the session's current transaction; the caller commits.

    The lock makes entries line up one after another until that commit, so two of them can
    never follow the same previous entry."""
    entry.details = json.loads(json.dumps(without_secrets(entry.details), default=str))
    await session.execute(_LOCK)
    prev_hash = (
        await session.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1))
    ) or GENESIS
    entry_id = await session.scalar(
        text("SELECT nextval(pg_get_serial_sequence('audit_log', 'id'))")
    )
    await session.execute(
        insert(AuditLog).values(
            id=entry_id,
            at=entry.at,
            username=entry.username,
            role=entry.role,
            action=entry.action,
            target=entry.target,
            result=entry.result,
            status=entry.status,
            details=entry.details,
            prev_hash=prev_hash,
            hash=chain_hash(prev_hash, entry_id, entry),
        )
    )


async def write_now(sessionmaker, entry: Entry) -> None:
    """Write an entry in a transaction of its own (refusals and failures)."""
    async with sessionmaker() as session:
        await append(session, entry)
        await session.commit()


def pending_of(session: AsyncSession) -> Pending | None:
    scope = session.info.get("audit_scope")
    return scope.get(SCOPE_KEY) if scope is not None else None


def set_ok_status(session: AsyncSession, status: int) -> None:
    """For an action whose success code depends on what it found (deploy: 201 or 200)."""
    pending = pending_of(session)
    if pending is not None and not pending.written:
        pending.ok_status = status


def annotate(session: AsyncSession, **fields: Any) -> None:
    """Fill in a request's entry before it is written (for example who tried to log in)."""
    pending = pending_of(session)
    if pending is not None and not pending.written:
        for name, value in fields.items():
            setattr(pending.entry, name, value)


async def write_pending_with_action(session: AsyncSession) -> Pending | None:
    """Called just before a request's session commits: the entry joins the action. The caller
    marks it written once the commit worked; if it fails, the middleware records the failure."""
    pending = pending_of(session)
    if pending is None or pending.written:
        return None
    pending.entry.result = "ok"
    pending.entry.status = pending.ok_status
    await append(session, pending.entry)
    return pending


@dataclass(frozen=True)
class Broken:
    entry_id: int
    at: datetime


async def verify(session: AsyncSession) -> tuple[int, str, Broken | None]:
    """Check the whole chain from the start: (entries, last hash, first broken entry)."""
    prev_hash, count = GENESIS, 0
    result = await session.stream_scalars(select(AuditLog).order_by(AuditLog.id))
    async for row in result:
        count += 1
        if row.prev_hash != prev_hash or row.hash != chain_hash(prev_hash, row.id, row):
            return count, prev_hash, Broken(row.id, row.at)
        prev_hash = row.hash
    return count, prev_hash, None
