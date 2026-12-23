"""Named users, login and roles (Phase 5 step 1). Each test name says which rule it checks."""

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from fakes.runtime import FakeClock
from support import alembic, create_key, create_team, register_cpu_model

ADMIN_TOKEN = "test-admin-token-" + "x" * 32  # as in conftest.py
PASSWORD = "correct horse battery"
OTHER_PASSWORD = "another long password"
ANY_ID = "00000000-0000-0000-0000-000000000000"
NOT_LOGGED_IN = "not logged in or session expired; run platform login"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def anon(app: FastAPI, engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """A client that is not logged in, on a control plane with no users at all."""
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE user_sessions, users"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def init(
    client: AsyncClient, name: str = "asha", password: str = PASSWORD, token: str = ADMIN_TOKEN
) -> Response:
    return await client.post(
        "/admin/init", json={"username": name, "password": password}, headers=bearer(token)
    )


async def login(client: AsyncClient, name: str = "asha", password: str = PASSWORD) -> Response:
    return await client.post("/admin/login", json={"username": name, "password": password})


async def token_of(client: AsyncClient, name: str = "asha", password: str = PASSWORD) -> str:
    response = await login(client, name, password)
    assert response.status_code == 200, response.text
    return response.json()["token"]


@pytest.fixture
async def admin(anon: AsyncClient) -> dict[str, str]:
    """The headers of the first admin, `asha`."""
    assert (await init(anon)).status_code == 201
    return bearer(await token_of(anon))


async def add_user(
    client: AsyncClient, admin: dict[str, str], name: str, role: str, team: str | None = None
) -> Response:
    body = {"username": name, "role": role, "password": PASSWORD}
    if team is not None:
        body["team"] = team
    return await client.post("/admin/users", json=body, headers=admin)


async def headers_for(
    client: AsyncClient, admin: dict[str, str], name: str, role: str, team: str | None = None
) -> dict[str, str]:
    response = await add_user(client, admin, name, role, team)
    assert response.status_code == 201, response.text
    return bearer(await token_of(client, name))


async def works(client: AsyncClient, headers: dict[str, str]) -> bool:
    return (await client.get("/admin/models", headers=headers)).status_code == 200


async def dump(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        users = (await conn.execute(text("SELECT u::text FROM users u"))).scalars().all()
        sessions = (await conn.execute(text("SELECT s::text FROM user_sessions s"))).scalars().all()
    return "\n".join([*users, *sessions])


# ---- first admin and upgrade: rules 1 to 4 ----


def test_users_rule1_upgrade_keeps_teams_keys_and_models(database_url: str) -> None:
    # Sync test: Alembic's async env.py runs its own event loop.
    async def run(*statements: str) -> list:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                return [await conn.execute(text(s)) for s in statements]
        finally:
            await engine.dispose()

    async def count() -> int:
        engine = create_async_engine(database_url)
        try:
            async with engine.connect() as conn:
                return await conn.scalar(
                    text("SELECT count(*) FROM api_keys k JOIN teams t ON t.id = k.team_id")
                )
        finally:
            await engine.dispose()

    asyncio.run(run("TRUNCATE users, user_sessions, api_keys, teams CASCADE"))
    alembic("downgrade", "0007")
    try:
        asyncio.run(
            run(
                "INSERT INTO teams (id, name, rate_limit_burst, rate_limit_per_second) "
                "VALUES (gen_random_uuid(), 'old', 1, 1)",
                "INSERT INTO api_keys (id, team_id, prefix, key_hash, allowed_models) "
                "SELECT gen_random_uuid(), id, 'sk-os-old', 'h', '{*}' FROM teams",
            )
        )
    finally:
        alembic("upgrade", "head")
    assert asyncio.run(count()) == 1


async def test_users_rule2_init_creates_the_first_admin_who_can_log_in(anon: AsyncClient) -> None:
    created = await init(anon)
    headers = bearer(await token_of(anon))
    users = (await anon.get("/admin/users", headers=headers)).json()["data"]

    assert created.status_code == 201
    assert [(u["username"], u["role"], u["disabled"]) for u in users] == [("asha", "admin", False)]


async def test_users_rule2_init_needs_the_admin_token(anon: AsyncClient) -> None:
    wrong = await init(anon, token="wrong-token")
    missing = await anon.post("/admin/init", json={"username": "asha", "password": PASSWORD})

    assert (wrong.status_code, missing.status_code) == (401, 401)
    assert (await login(anon)).status_code == 401


async def test_users_rule3_a_second_init_is_refused(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    second = await init(anon, name="mallory")

    assert second.status_code == 409
    assert second.json()["detail"] == "an admin already exists; use platform login"
    assert (await login(anon, "mallory")).status_code == 401


async def test_users_rule3_of_simultaneous_inits_only_one_succeeds(anon: AsyncClient) -> None:
    answers = await asyncio.gather(*(init(anon, name=f"user{i}") for i in range(4)))

    assert sorted(a.status_code for a in answers) == [201, 409, 409, 409]


async def test_users_rule4_the_admin_token_works_nowhere_else(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    for path in ("/admin/models", "/admin/users", "/admin/teams", "/admin/keys"):
        assert (await anon.get(path, headers=bearer(ADMIN_TOKEN))).status_code == 401, path


# ---- login: rules 5 to 13 ----


async def test_users_rule5_token_expires_after_12_hours(
    anon: AsyncClient, admin: dict[str, str], clock: FakeClock
) -> None:
    clock.advance(hours=11, minutes=59)
    before = await works(anon, admin)
    clock.advance(minutes=2)
    after = await anon.get("/admin/models", headers=admin)

    assert before is True
    assert (after.status_code, after.json()["detail"]) == (401, NOT_LOGGED_IN)


async def test_users_rule5_and_6_only_hashes_are_stored(
    anon: AsyncClient, admin: dict[str, str], engine: AsyncEngine
) -> None:
    stored = await dump(engine)

    assert admin["Authorization"].removeprefix("Bearer ") not in stored
    assert PASSWORD not in stored
    assert "$argon2id$" in stored


async def test_users_rule6_passwords_and_hashes_are_never_returned(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    answers = [
        await add_user(anon, admin, "ravi", "user"),
        await anon.get("/admin/users", headers=admin),
        await login(anon, "ravi"),
        await login(anon, "ravi", OTHER_PASSWORD),
        # Broken requests: the error must not repeat what was sent.
        await anon.post("/admin/login", json={"password": PASSWORD}),
        await anon.post("/admin/login", json={"username": 5, "password": [PASSWORD]}),
        await anon.post(
            "/admin/users", json={"username": "x", "password": PASSWORD}, headers=admin
        ),
    ]
    for answer in answers:
        assert PASSWORD not in answer.text and OTHER_PASSWORD not in answer.text
        assert "argon2" not in answer.text


@pytest.mark.parametrize(
    ("password", "code"),
    [("s" * 14, 422), ("s" * 15, 201), ("s" * 128, 201), ("s" * 129, 422)],
)
async def test_users_rule7_password_length_everywhere(
    anon: AsyncClient, admin: dict[str, str], password: str, code: int
) -> None:
    ok = 200 if code == 201 else code
    create = await anon.post(
        "/admin/users",
        json={"username": "ravi", "role": "user", "password": password},
        headers=admin,
    )
    await add_user(anon, admin, "ravi", "user")
    reset = await anon.post(
        "/admin/users/ravi/reset-password", json={"password": password}, headers=admin
    )
    own = await anon.post("/admin/passwd", json={"password": password}, headers=admin)

    assert (create.status_code, reset.status_code, own.status_code) == (code, ok, ok)
    for answer in (create, reset, own):
        assert password not in answer.text
        if code == 422:
            assert "password must have 15 to 128 characters" in answer.text


async def test_users_rule7_init_checks_the_password_length(anon: AsyncClient) -> None:
    short = await init(anon, password="s" * 14)

    assert short.status_code == 422
    assert "s" * 14 not in short.text
    assert (await init(anon)).status_code == 201


async def test_users_rule9_all_login_failures_look_the_same(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    await add_user(anon, admin, "ravi", "user")
    await add_user(anon, admin, "gone", "user")
    await anon.post("/admin/users/gone/disable", headers=admin)

    answers = [
        await login(anon, "ravi", OTHER_PASSWORD),
        await login(anon, "nobody"),
        await login(anon, "gone"),
    ]

    assert {(a.status_code, a.json()["detail"]) for a in answers} == {
        (401, "wrong username or password")
    }


@pytest.mark.parametrize("name", ["asha", "nobody"])
async def test_users_rule10_five_failures_block_the_username_for_5_minutes(
    anon: AsyncClient, admin: dict[str, str], clock: FakeClock, name: str
) -> None:
    await add_user(anon, admin, "ravi", "user")
    codes = [(await login(anon, name, OTHER_PASSWORD)).status_code for _ in range(5)]
    blocked = await login(anon, name)
    someone_else = await login(anon, "ravi")
    clock.advance(minutes=5, seconds=1)
    later = await login(anon, name)

    assert codes == [401] * 5
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 300
    assert someone_else.status_code == 200
    assert later.status_code == (200 if name == "asha" else 401)


async def test_users_rule10_a_restart_resets_the_count(
    anon: AsyncClient, admin: dict[str, str], make_app: Callable[..., FastAPI]
) -> None:
    for _ in range(5):
        await login(anon, "asha", OTHER_PASSWORD)
    restarted = make_app()
    async with AsyncClient(transport=ASGITransport(app=restarted), base_url="http://t") as c:
        answer = await login(c)
    await restarted.state.engine.dispose()

    assert answer.status_code == 200


async def test_users_rule12_missing_or_unknown_token(anon: AsyncClient) -> None:
    for headers in ({}, bearer("unknown"), {"Authorization": "Basic abc"}):
        answer = await anon.get("/admin/models", headers=headers)
        assert (answer.status_code, answer.json()["detail"]) == (401, NOT_LOGGED_IN)
        assert answer.headers["WWW-Authenticate"] == "Bearer"


async def test_users_rule13_logout_ends_only_this_session(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    other = bearer(await token_of(anon))

    assert (await anon.post("/admin/logout", headers=admin)).status_code == 200
    assert await works(anon, admin) is False
    assert await works(anon, other) is True


# ---- users: rules 14 to 19 ----


async def test_users_rule14_create_errors(anon: AsyncClient, admin: dict[str, str]) -> None:
    first = await add_user(anon, admin, "ravi", "user")
    duplicate = await add_user(anon, admin, "ravi", "user")
    bad_role = await add_user(anon, admin, "meera", "boss")
    bad_name = await add_user(anon, admin, "Meera!", "user")
    no_team = await add_user(anon, admin, "meera", "deployer", "ghost")

    codes = [r.status_code for r in (first, duplicate, bad_role, bad_name, no_team)]
    assert codes == [201, 409, 422, 422, 404]
    assert duplicate.json()["detail"] == "user 'ravi' already exists"
    assert no_team.json()["detail"] == "team 'ghost' does not exist"


async def test_users_rule15_team_is_for_deployers_only(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    await anon.post("/admin/teams", json={"name": "alpha"}, headers=admin)
    without = await add_user(anon, admin, "ravi", "deployer")
    user = await add_user(anon, admin, "ravi", "user", "alpha")
    boss = await add_user(anon, admin, "ravi", "admin", "alpha")
    right = await add_user(anon, admin, "ravi", "deployer", "alpha")

    assert [r.status_code for r in (without, user, boss, right)] == [422, 422, 422, 201]


async def test_users_rule16_list_shows_the_agreed_columns(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    await anon.post("/admin/teams", json={"name": "alpha"}, headers=admin)
    await add_user(anon, admin, "ravi", "deployer", "alpha")

    users = (await anon.get("/admin/users", headers=admin)).json()["data"]

    assert [set(u) for u in users] == [{"username", "role", "team", "disabled", "created_at"}] * 2
    assert {u["username"]: u["team"] for u in users} == {"asha": None, "ravi": "alpha"}


async def test_users_rule17_disable_ends_sessions_and_enable_reverses_it(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    ravi = await headers_for(anon, admin, "ravi", "user")

    disabled = await anon.post("/admin/users/ravi/disable", headers=admin)
    old_session = await works(anon, ravi)
    while_disabled = await login(anon, "ravi")
    enabled = await anon.post("/admin/users/ravi/enable", headers=admin)

    assert (disabled.status_code, enabled.status_code) == (200, 200)
    assert disabled.json()["disabled"] is True and enabled.json()["disabled"] is False
    assert old_session is False and while_disabled.status_code == 401
    assert await works(anon, ravi) is False  # the old session does not come back
    assert (await login(anon, "ravi")).status_code == 200


async def test_users_rule17_unknown_user_is_404(anon: AsyncClient, admin: dict[str, str]) -> None:
    for action in ("disable", "enable"):
        answer = await anon.post(f"/admin/users/ghost/{action}", headers=admin)
        assert (answer.status_code, answer.json()["detail"]) == (404, "user 'ghost' does not exist")


async def test_users_rule18_the_last_active_admin_stays(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    alone = await anon.post("/admin/users/asha/disable", headers=admin)
    await add_user(anon, admin, "meera", "admin")
    with_second = await anon.post("/admin/users/meera/disable", headers=admin)
    alone_again = await anon.post("/admin/users/asha/disable", headers=admin)

    assert [r.status_code for r in (alone, with_second, alone_again)] == [409, 200, 409]


async def test_users_rule18_two_admins_disabling_each_other_leave_one(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    meera = await headers_for(anon, admin, "meera", "admin")
    await asyncio.gather(
        anon.post("/admin/users/meera/disable", headers=admin),
        anon.post("/admin/users/asha/disable", headers=meera),
    )

    assert [await works(anon, h) for h in (admin, meera)].count(True) == 1


async def test_users_rule18_users_cannot_be_deleted(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    await add_user(anon, admin, "ravi", "user")

    assert (await anon.delete("/admin/users/ravi", headers=admin)).status_code in (404, 405)
    assert (await login(anon, "ravi")).status_code == 200


async def test_users_rule19_passwd_changes_own_password_and_ends_other_sessions(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    ravi = await headers_for(anon, admin, "ravi", "user")
    other = bearer(await token_of(anon, "ravi"))

    changed = await anon.post("/admin/passwd", json={"password": OTHER_PASSWORD}, headers=ravi)

    assert changed.status_code == 200
    assert [await works(anon, h) for h in (ravi, other, admin)] == [True, False, True]
    assert (await login(anon, "ravi")).status_code == 401
    assert (await login(anon, "ravi", OTHER_PASSWORD)).status_code == 200


async def test_users_rule19_admin_resets_a_password(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    ravi = await headers_for(anon, admin, "ravi", "user")
    body = {"password": OTHER_PASSWORD}

    reset = await anon.post("/admin/users/ravi/reset-password", json=body, headers=admin)
    unknown = await anon.post("/admin/users/ghost/reset-password", json=body, headers=admin)

    assert (reset.status_code, unknown.status_code) == (200, 404)
    assert [await works(anon, h) for h in (ravi, admin)] == [False, True]
    assert (await login(anon, "ravi", OTHER_PASSWORD)).status_code == 200


# ---- roles: rules 20 to 25 ----

PASSWORD_BODY = {"password": PASSWORD}
# (method, path as the app declares it, a real path, body, roles that may use it)
A, D, U = "admin", "deployer", "user"
GRID: list[tuple[str, str, str, dict | None, set[str]]] = [
    ("POST", "/admin/logout", "/admin/logout", None, {A, D, U}),
    ("POST", "/admin/passwd", "/admin/passwd", PASSWORD_BODY, {A, D, U}),
    ("GET", "/admin/users", "/admin/users", None, {A}),
    ("POST", "/admin/users", "/admin/users", {}, {A}),
    ("POST", "/admin/users/{name}/disable", "/admin/users/ghost/disable", None, {A}),
    ("POST", "/admin/users/{name}/enable", "/admin/users/ghost/enable", None, {A}),
    (
        "POST",
        "/admin/users/{name}/reset-password",
        "/admin/users/ghost/reset-password",
        PASSWORD_BODY,
        {A},
    ),
    ("GET", "/admin/teams", "/admin/teams", None, {A, D}),
    ("POST", "/admin/teams", "/admin/teams", {}, {A}),
    ("PATCH", "/admin/teams/{name}", "/admin/teams/ghost", {"burst": 5}, {A}),
    ("GET", "/admin/keys", "/admin/keys", None, {A, D}),
    ("POST", "/admin/keys", "/admin/keys", {}, {A, D}),
    ("POST", "/admin/keys/{key_id}/revoke", f"/admin/keys/{ANY_ID}/revoke", None, {A, D}),
    ("GET", "/admin/models", "/admin/models", None, {A, D, U}),
    ("POST", "/admin/models", "/admin/models", {}, {A, D}),
    (
        "GET",
        "/admin/models/{name}/versions/{version}",
        "/admin/models/m/versions/1",
        None,
        {A, D, U},
    ),
    (
        "DELETE",
        "/admin/models/{name}/versions/{version}",
        "/admin/models/m/versions/1",
        None,
        {A, D},
    ),
    (
        "POST",
        "/admin/models/{name}/versions/{version}/verify",
        "/admin/models/m/versions/1/verify",
        None,
        {A, D},
    ),
    ("GET", "/admin/deployments", "/admin/deployments", None, {A, D, U}),
    ("POST", "/admin/deployments", "/admin/deployments", {}, {A, D}),
    ("GET", "/admin/deployments/{name}/{version}", "/admin/deployments/m/1", None, {A, D, U}),
    (
        "POST",
        "/admin/deployments/{name}/{version}/undeploy",
        "/admin/deployments/m/1/undeploy",
        None,
        {A, D},
    ),
    (
        "GET",
        "/admin/deployments/{name}/{version}/logs",
        "/admin/deployments/m/1/logs",
        None,
        {A, D},
    ),
    ("POST", "/admin/evals", "/admin/evals", {}, {A, D}),
    ("GET", "/admin/evals/runs/{run_id}", f"/admin/evals/runs/{ANY_ID}", None, {A, D, U}),
    ("GET", "/admin/evals/{name}/{version}/latest", "/admin/evals/m/1/latest", None, {A, D, U}),
    ("PUT", "/admin/traffic/{name}", "/admin/traffic/m", {}, {A, D}),
    ("GET", "/admin/traffic/{name}", "/admin/traffic/m", None, {A, D, U}),
    ("DELETE", "/admin/traffic/{name}", "/admin/traffic/m", None, {A, D}),
    ("POST", "/admin/rollouts", "/admin/rollouts", {}, {A, D}),
    ("GET", "/admin/rollouts", "/admin/rollouts", None, {A, D, U}),
    ("POST", "/admin/rollouts/{name}/rollback", "/admin/rollouts/m/rollback", None, {A, D}),
    # Phase 5 step 2: the audit log (audit rule 17).
    ("GET", "/admin/audit", "/admin/audit", None, {A}),
    ("GET", "/admin/audit/verify", "/admin/audit/verify", None, {A}),
]
OPEN = {("POST", "/admin/init"), ("POST", "/admin/login")}


async def test_users_rule20_to_25_every_role_on_every_endpoint(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    await anon.post("/admin/teams", json={"name": "alpha"}, headers=admin)
    headers = {
        A: await headers_for(anon, admin, "boss", A),
        D: await headers_for(anon, admin, "dev", D, "alpha"),
        U: await headers_for(anon, admin, "viewer", U),
    }
    # Logout would end the session the rest of the grid needs, so it goes last.
    for method, _, path, body, allowed in sorted(GRID, key=lambda row: "logout" in row[1]):
        for role in (A, D, U):
            answer = await anon.request(method, path, json=body, headers=headers[role])
            where = (method, path, role, answer.status_code, answer.text)
            if role in allowed:
                assert answer.status_code not in (401, 403), where
            else:
                assert answer.status_code == 403, where
                assert answer.json()["detail"] == f"your role ({role}) may not do this", where
        assert (await anon.request(method, path, json=body)).status_code == 401, path


async def test_users_rule25_the_grid_covers_every_admin_endpoint(app: FastAPI) -> None:
    declared = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if path.startswith("/admin")
    }

    assert declared == {(method, path) for method, path, *_ in GRID} | OPEN


async def test_users_rule24_a_forbidden_action_changes_nothing(
    anon: AsyncClient, admin: dict[str, str]
) -> None:
    viewer = await headers_for(anon, admin, "viewer", U)

    refused = await anon.post("/admin/teams", json={"name": "sneaky"}, headers=viewer)

    assert refused.status_code == 403
    assert (await anon.get("/admin/teams", headers=admin)).json()["data"] == []


async def test_users_rule22_a_deployer_manages_only_their_teams_keys(
    anon: AsyncClient, client: AsyncClient, admin: dict[str, str]
) -> None:
    # `client` lost its own user when `anon` emptied the users; it borrows asha's login.
    client.headers.update(admin)
    await create_team(client, "alpha")
    await create_team(client, "beta")
    theirs = await create_key(client, team="beta")
    dev = await headers_for(anon, admin, "dev", D, "alpha")

    own = await anon.post("/admin/keys", json={"team": "alpha"}, headers=dev)
    other = await anon.post("/admin/keys", json={"team": "beta"}, headers=dev)
    listed = (await anon.get("/admin/keys", headers=dev)).json()["data"]
    revoke_other = await anon.post(f"/admin/keys/{theirs['id']}/revoke", headers=dev)
    still = {k["id"]: k["revoked_at"] for k in (await client.get("/admin/keys")).json()["data"]}
    revoke_own = await anon.post(f"/admin/keys/{own.json()['id']}/revoke", headers=dev)

    assert (own.status_code, other.status_code) == (201, 403)
    assert [k["team"] for k in listed] == ["alpha"]
    assert (revoke_other.status_code, revoke_other.json()["detail"]) == (404, "API key not found")
    assert still[theirs["id"]] is None
    assert revoke_own.status_code == 200


# ---- existing features: rules 26 and 29 ----


async def test_users_rule26_added_by_is_the_username_and_admin_is_refused(
    anon: AsyncClient, client: AsyncClient, admin: dict[str, str], models_dir: Path
) -> None:
    client.headers.update(admin)
    model = await register_cpu_model(client, models_dir)
    refused = await add_user(anon, admin, "admin", "admin")

    assert model["added_by"] == "asha"
    assert refused.status_code == 422


async def test_users_rule26_init_refuses_the_username_admin(anon: AsyncClient) -> None:
    assert (await init(anon, name="admin")).status_code == 422


async def test_users_rule29_health_stays_open(anon: AsyncClient) -> None:
    """Phase 5 step 3 rules 5 and 7 now put tokens on the route list and /metrics."""
    assert (await anon.get("/healthz")).status_code == 200


async def test_users_the_gateway_role_cannot_read_users(
    anon: AsyncClient, gateway_dsn: str
) -> None:
    conn = await asyncpg.connect(gateway_dsn)
    try:
        for table in ("users", "user_sessions"):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.fetch(f"SELECT * FROM {table}")
    finally:
        await conn.close()


# ---- rules 30 to 32: ./dev.sh reset-admin (the part inside the control plane container) ----


def _reset_admin(database_url: str, name: str, password: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "controlplane.features.users.reset_admin", name],
        input=password + "\n",
        capture_output=True,
        text=True,
        env={**os.environ, "CONTROLPLANE_DATABASE_URL": database_url},
        timeout=60,
    )


async def test_users_rule30_reset_admin_sets_the_password_and_ends_sessions(
    anon: AsyncClient, admin: dict[str, str], app_database_url: str
) -> None:
    done = await asyncio.to_thread(_reset_admin, app_database_url, "asha", OTHER_PASSWORD)

    assert done.returncode == 0, done.stderr
    assert OTHER_PASSWORD not in done.stdout + done.stderr
    assert await works(anon, admin) is False
    assert (await login(anon)).status_code == 401
    assert (await login(anon, "asha", OTHER_PASSWORD)).status_code == 200


async def test_users_rule31_reset_admin_refuses_everyone_but_active_admins(
    anon: AsyncClient, admin: dict[str, str], app_database_url: str
) -> None:
    await add_user(anon, admin, "ravi", "user")
    await add_user(anon, admin, "gone", "admin")
    await anon.post("/admin/users/gone/disable", headers=admin)

    results = [
        await asyncio.to_thread(_reset_admin, app_database_url, name, password)
        for name, password in (
            ("ghost", OTHER_PASSWORD),
            ("ravi", OTHER_PASSWORD),
            ("gone", OTHER_PASSWORD),
            ("asha", "too short"),
        )
    ]

    assert [r.returncode for r in results] == [1, 1, 1, 1]
    assert all(r.stderr.startswith("error: ") and "Traceback" not in r.stderr for r in results)
    assert "too short" not in results[3].stderr
    assert await works(anon, admin) is True
    assert (await login(anon, "ravi")).status_code == 200
