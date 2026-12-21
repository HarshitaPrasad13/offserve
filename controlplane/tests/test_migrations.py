"""The gateway role's privileges and the migration's downgrade."""

import asyncio

import asyncpg
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from support import alembic, create_team

GATEWAY_QUERY = (
    "SELECT k.key_hash, k.prefix, k.allowed_models, t.name AS team, t.rate_limit_burst, "
    "t.rate_limit_per_second FROM api_keys k JOIN teams t ON t.id = k.team_id "
    "WHERE k.revoked_at IS NULL"
)


async def test_gateway_role_can_only_read(client: AsyncClient, gateway_dsn: str) -> None:
    await create_team(client, "alpha")
    created = (await client.post("/admin/keys", json={"team": "alpha"})).json()

    conn = await asyncpg.connect(gateway_dsn)
    try:
        rows = await conn.fetch(GATEWAY_QUERY)
        assert [r["prefix"] for r in rows] == [created["prefix"]]
        assert rows[0]["team"] == "alpha"

        for statement in (
            "INSERT INTO teams (id, name, rate_limit_burst, rate_limit_per_second) "
            "VALUES (gen_random_uuid(), 'evil', 1, 1)",
            "UPDATE api_keys SET revoked_at = NULL",
            "DELETE FROM api_keys",
            "UPDATE teams SET rate_limit_burst = 1000",
            "DELETE FROM teams",
        ):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(statement)
    finally:
        await conn.close()


def test_downgrade_removes_tables_and_role(database_url: str) -> None:
    # Sync test: Alembic's async env.py runs its own event loop.
    async def schema_state() -> tuple:
        engine = create_async_engine(database_url)
        try:
            async with engine.connect() as conn:
                return (
                    await conn.execute(
                        text(
                            "SELECT to_regclass('teams'), to_regclass('api_keys'), "
                            "to_regclass('models'), to_regclass('model_versions'), "
                            "to_regclass('model_files'), to_regclass('deployments'), "
                            "(SELECT count(*) FROM pg_roles WHERE rolname = 'offserve_gateway')"
                        )
                    )
                ).one()
        finally:
            await engine.dispose()

    alembic("downgrade", "base")
    try:
        assert tuple(asyncio.run(schema_state())) == (None,) * 6 + (0,)
    finally:
        alembic("upgrade", "head")
    assert tuple(asyncio.run(schema_state())) == (
        "teams",
        "api_keys",
        "models",
        "model_versions",
        "model_files",
        "deployments",
        1,
    )
