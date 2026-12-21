"""Admin key API against a real PostgreSQL built by the real migration."""

import uuid

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from controlplane.features.keys.service import hash_key
from support import create_key, create_team


async def test_create_key_returns_key_once_and_stores_only_hash(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    await create_team(client, "alpha")
    created = await create_key(client, team="alpha")
    key = created["key"]
    assert key.startswith("sk-os-")
    assert created["prefix"] == key[:12]
    assert created["team"] == "alpha"
    assert created["allowed_models"] == ["*"]
    assert created["created_at"]

    async with engine.connect() as conn:
        query = text("SELECT * FROM api_keys WHERE id = :id")
        row = (await conn.execute(query, {"id": created["id"]})).mappings().one()
    assert row["key_hash"] == hash_key(key)
    assert row["prefix"] == key[:12]
    assert key not in [str(v) for v in row.values()]


async def test_create_key_for_unknown_team_is_404_and_creates_nothing(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    response = await client.post("/admin/keys", json={"team": "ghost"})
    assert response.status_code == 404
    assert response.json()["detail"] == "team 'ghost' does not exist; create the team first"

    async with engine.connect() as conn:
        teams = (await conn.execute(text("SELECT count(*) FROM teams"))).scalar_one()
        keys = (await conn.execute(text("SELECT count(*) FROM api_keys"))).scalar_one()
    assert (teams, keys) == (0, 0)


async def test_create_key_validates_body(client: AsyncClient) -> None:
    await create_team(client, "ok")
    bad_bodies = [
        {"team": "Upper"},
        {"team": ""},
        {"team": "x" * 65},
        {"team": "ok", "allowed_models": []},
        # Rate limits belong to the team now; sending them here is a mistake, not ignored.
        {"team": "ok", "burst": 5},
        {"team": "ok", "refill_per_second": 1.0},
    ]
    for body in bad_bodies:
        response = await client.post("/admin/keys", json=body)
        assert response.status_code == 422, body


async def test_list_keys_newest_first_without_secrets(client: AsyncClient) -> None:
    await create_team(client, "alpha")
    await create_team(client, "beta")
    first = await create_key(client, team="alpha")
    second = await create_key(client, team="beta", allowed_models=["a", "b"])

    response = await client.get("/admin/keys")
    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["id"] for item in data] == [second["id"], first["id"]]
    assert set(data[0]) == {"id", "prefix", "team", "allowed_models", "created_at", "revoked_at"}
    assert data[0]["team"] == "beta"
    assert data[0]["allowed_models"] == ["a", "b"]
    assert data[0]["revoked_at"] is None
    assert first["key"] not in response.text
    assert second["key"] not in response.text
    assert hash_key(first["key"]) not in response.text


async def test_revoke_is_idempotent(client: AsyncClient) -> None:
    await create_team(client, "alpha")
    created = await create_key(client, team="alpha")

    first = await client.post(f"/admin/keys/{created['id']}/revoke")
    assert first.status_code == 200
    assert first.json()["revoked_at"] is not None
    assert first.json()["id"] == created["id"]

    second = await client.post(f"/admin/keys/{created['id']}/revoke")
    assert second.status_code == 200
    assert second.json()["revoked_at"] == first.json()["revoked_at"]


async def test_revoke_unknown_or_malformed_id_is_404(client: AsyncClient) -> None:
    for key_id in (str(uuid.uuid4()), "not-a-uuid"):
        response = await client.post(f"/admin/keys/{key_id}/revoke")
        assert response.status_code == 404
        assert "detail" in response.json()


async def test_admin_endpoints_require_token(client: AsyncClient) -> None:
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong-token"}):
        for method, path, body in (
            ("POST", "/admin/keys", {"team": "alpha"}),
            ("GET", "/admin/keys", None),
            ("POST", f"/admin/keys/{uuid.uuid4()}/revoke", None),
            ("POST", "/admin/teams", {"name": "alpha"}),
            ("GET", "/admin/teams", None),
            ("PATCH", "/admin/teams/alpha", {"burst": 5}),
        ):
            response = await client.request(method, path, headers=headers, json=body)
            assert response.status_code == 401, (method, path, headers)
            assert "detail" in response.json()
