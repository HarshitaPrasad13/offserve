"""Admin team API against a real PostgreSQL built by the real migration."""

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from support import create_key, create_team


async def test_create_team_with_defaults(client: AsyncClient, engine: AsyncEngine) -> None:
    team = await create_team(client, "defaults")
    assert team["name"] == "defaults"
    assert (team["burst"], team["refill_per_second"]) == (20, 2.0)
    assert team["active_keys"] == 0
    assert team["created_at"]

    async with engine.connect() as conn:
        query = text("SELECT * FROM teams WHERE name = 'defaults'")
        row = (await conn.execute(query)).mappings().one()
    assert (row["rate_limit_burst"], row["rate_limit_per_second"]) == (20, 2.0)


async def test_create_team_with_explicit_limits(client: AsyncClient) -> None:
    team = await create_team(client, "limited", burst=2, refill_per_second=0.1)
    assert (team["burst"], team["refill_per_second"]) == (2, 0.1)


async def test_create_existing_team_is_409_and_keeps_limits(client: AsyncClient) -> None:
    await create_team(client, "limited", burst=2, refill_per_second=0.1)

    response = await client.post(
        "/admin/teams", json={"name": "limited", "burst": 99, "refill_per_second": 9.0}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "team 'limited' already exists"

    teams = (await client.get("/admin/teams")).json()["data"]
    assert [(t["name"], t["burst"], t["refill_per_second"]) for t in teams] == [("limited", 2, 0.1)]


async def test_create_team_validates_body(client: AsyncClient) -> None:
    bad_bodies = [
        {},
        {"name": "Upper"},
        {"name": ""},
        {"name": "x" * 65},
        {"name": "ok", "burst": 0},
        {"name": "ok", "refill_per_second": 0},
        {"name": "ok", "colour": "blue"},
    ]
    for body in bad_bodies:
        response = await client.post("/admin/teams", json=body)
        assert response.status_code == 422, body


async def test_list_teams_by_name_with_active_key_counts(client: AsyncClient) -> None:
    await create_team(client, "zeta")
    await create_team(client, "alpha")
    await create_team(client, "empty")
    await create_key(client, team="alpha")
    revoked = await create_key(client, team="alpha")
    await create_key(client, team="zeta")
    await client.post(f"/admin/keys/{revoked['id']}/revoke")

    response = await client.get("/admin/teams")
    assert response.status_code == 200
    data = response.json()["data"]
    assert [(t["name"], t["active_keys"]) for t in data] == [
        ("alpha", 1),
        ("empty", 0),
        ("zeta", 1),
    ]
    assert set(data[0]) == {"name", "burst", "refill_per_second", "active_keys", "created_at"}


async def test_update_changes_only_the_given_limits(client: AsyncClient) -> None:
    await create_team(client, "alpha", burst=2, refill_per_second=0.5)
    await create_key(client, team="alpha")

    response = await client.patch("/admin/teams/alpha", json={"burst": 50})
    assert response.status_code == 200
    body = response.json()
    assert (body["burst"], body["refill_per_second"], body["active_keys"]) == (50, 0.5, 1)

    response = await client.patch("/admin/teams/alpha", json={"refill_per_second": 4.0})
    assert (response.json()["burst"], response.json()["refill_per_second"]) == (50, 4.0)

    response = await client.patch("/admin/teams/alpha", json={"burst": 3, "refill_per_second": 1})
    assert (response.json()["burst"], response.json()["refill_per_second"]) == (3, 1.0)

    listed = (await client.get("/admin/teams")).json()["data"][0]
    assert (listed["burst"], listed["refill_per_second"]) == (3, 1.0)


async def test_update_unknown_team_is_404(client: AsyncClient) -> None:
    response = await client.patch("/admin/teams/ghost", json={"burst": 5})
    assert response.status_code == 404
    assert response.json()["detail"] == "team 'ghost' does not exist"


async def test_update_validates_body_and_name(client: AsyncClient) -> None:
    await create_team(client, "alpha")
    for body in ({}, {"burst": None, "refill_per_second": None}, {"burst": 0}, {"name": "x"}):
        response = await client.patch("/admin/teams/alpha", json=body)
        assert response.status_code == 422, body

    response = await client.patch("/admin/teams/Bad%20Name", json={"burst": 5})
    assert response.status_code == 422
