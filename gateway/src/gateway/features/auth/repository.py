"""Reads active keys straight from the control plane's tables (read-only role)."""

import asyncpg

from gateway.features.auth.models import KeyRecord
from gateway.features.auth.service import KeyLoader

ACTIVE_KEYS_SQL = (
    "SELECT k.key_hash, k.prefix, k.allowed_models, t.name AS team, t.rate_limit_burst, "
    "t.rate_limit_per_second FROM api_keys k JOIN teams t ON t.id = k.team_id "
    "WHERE k.revoked_at IS NULL"
)


def postgres_key_loader(dsn: str) -> KeyLoader:
    async def load() -> list[KeyRecord]:
        conn = await asyncpg.connect(dsn, timeout=5)
        try:
            rows = await conn.fetch(ACTIVE_KEYS_SQL, timeout=5)
        finally:
            await conn.close()
        return [
            KeyRecord(
                key_hash=row["key_hash"],
                prefix=row["prefix"],
                team=row["team"],
                allowed_models=tuple(row["allowed_models"]),
                rate_limit_burst=row["rate_limit_burst"],
                rate_limit_per_second=row["rate_limit_per_second"],
            )
            for row in rows
        ]

    return load
