import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from controlplane.features.keys.models import ApiKey
from controlplane.features.teams import service as teams

KEY_PREFIX = "sk-os-"
DISPLAY_PREFIX_LENGTH = 12


def hash_key(key: str) -> str:
    """SHA-256 hex of the key. The gateway computes the same hash to look keys up."""
    return hashlib.sha256(key.encode()).hexdigest()


def generate_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


class TeamNotFoundError(Exception):
    def __init__(self, team_name: str) -> None:
        super().__init__(team_name)
        self.team_name = team_name


async def create_key(
    session: AsyncSession,
    *,
    team_name: str,
    allowed_models: list[str],
    key_id: uuid.UUID | None = None,
    key: str | None = None,
) -> tuple[ApiKey, str]:
    """Create a key for an existing team. Returns the row and the full key.

    Raises TeamNotFoundError if the team does not exist. Only the hash and the display prefix
    are stored; the caller must show the key exactly once.
    """
    team = await teams.get_team(session, team_name)
    if team is None:
        raise TeamNotFoundError(team_name)
    key = key or generate_key()
    api_key = ApiKey(
        id=key_id or uuid.uuid4(),
        team=team,
        prefix=key[:DISPLAY_PREFIX_LENGTH],
        key_hash=hash_key(key),
        allowed_models=allowed_models,
    )
    session.add(api_key)
    await session.commit()
    return api_key, key


async def list_keys(session: AsyncSession) -> list[ApiKey]:
    result = await session.execute(
        select(ApiKey).order_by(ApiKey.created_at.desc(), ApiKey.id.desc())
    )
    return list(result.scalars())


async def revoke_key(
    session: AsyncSession,
    key_id: uuid.UUID,
    may_use_team: Callable[[str], bool] = lambda team: True,
) -> ApiKey | None:
    """Revoke the key. Revoking again keeps the first revoked_at. Returns None if the key is
    unknown or belongs to a team the caller may not use."""
    api_key = (
        await session.execute(select(ApiKey).where(ApiKey.id == key_id).with_for_update(of=ApiKey))
    ).scalar_one_or_none()
    if api_key is None or not may_use_team(api_key.team.name):
        return None
    if api_key.revoked_at is None:
        api_key.revoked_at = datetime.now(UTC)
    await session.commit()
    return api_key
