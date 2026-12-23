"""The audit log (Phase 5 step 2). Each test name says which rule it checks.

Rule numbers are those of the step 2 list; `q1` is the answer to question 1 (the platform's own
rollout decisions are recorded as user `system`)."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, timedelta
from pathlib import Path

import asyncpg
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from fakes.gateway_metrics import FakeGatewayMetrics
from fakes.runtime import FakeClock
from rollout_helpers import (
    NAME,
    chats,
    eval_idle,
    rollout,
    setup,
    start,
    to_canary,
    wrong_answers,
)
from support import SESSION_TOKEN, alembic, create_team, seed_session

ADMIN_TOKEN = "test-admin-token-" + "x" * 32  # as in conftest.py
PASSWORD = "correct horse battery"
OTHER_PASSWORD = "another long password"
VIEWER_TOKEN = "viewer-session-token-" + "v" * 32
GENESIS = "0" * 64
STEP = 600


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def rows(engine: AsyncEngine) -> list[dict]:
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT * FROM audit_log ORDER BY id"))
        return [dict(row._mapping) for row in result]


async def dump(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        return "\n".join(
            (await conn.execute(text("SELECT a::text FROM audit_log a"))).scalars().all()
        )


def summary(entries: list[dict]) -> list[tuple]:
    return [(e["username"], e["action"], e["target"], e["result"], e["status"]) for e in entries]


@pytest.fixture
async def viewer(app: FastAPI, engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """A logged-in user with the role `user` (read only)."""
    async with engine.begin() as conn:
        await seed_session(conn, "viewer", "user", VIEWER_TOKEN)
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test", headers=bearer(VIEWER_TOKEN)
    ) as c:
        yield c


@pytest.fixture
async def anon(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def login(client: AsyncClient, name: str, password: str):
    return await client.post("/admin/login", json={"username": name, "password": password})


async def add_user(client: AsyncClient, name: str, role: str = "user") -> None:
    body = {"username": name, "role": role, "password": PASSWORD}
    assert (await client.post("/admin/users", json=body)).status_code == 201


# ---- rule 1: every change writes one entry, whatever its result ----


async def test_audit_rule1_ok_failed_and_denied_each_write_one_entry(
    client: AsyncClient, viewer: AsyncClient, engine: AsyncEngine
) -> None:
    await create_team(client, "alpha")
    duplicate = await client.post("/admin/teams", json={"name": "alpha"})
    refused = await viewer.post("/admin/teams", json={"name": "beta"})

    assert (duplicate.status_code, refused.status_code) == (409, 403)
    assert summary(await rows(engine)) == [
        ("tester", "teams.create", "alpha", "ok", 201),
        ("tester", "teams.create", "alpha", "failed", 409),
        ("viewer", "teams.create", "beta", "denied", 403),
    ]


# Every /admin endpoint that changes something, and its action name in the audit log.
ACTIONS = {
    ("POST", "/admin/init"): "init",
    ("POST", "/admin/login"): "login",
    ("POST", "/admin/logout"): "logout",
    ("POST", "/admin/passwd"): "passwd",
    ("POST", "/admin/users"): "users.create",
    ("POST", "/admin/users/{name}/disable"): "users.disable",
    ("POST", "/admin/users/{name}/enable"): "users.enable",
    ("POST", "/admin/users/{name}/reset-password"): "users.reset-password",
    ("POST", "/admin/teams"): "teams.create",
    ("PATCH", "/admin/teams/{name}"): "teams.update",
    ("POST", "/admin/keys"): "keys.create",
    ("POST", "/admin/keys/{key_id}/revoke"): "keys.revoke",
    ("POST", "/admin/models"): "models.add",
    ("DELETE", "/admin/models/{name}/versions/{version}"): "models.delete",
    ("POST", "/admin/models/{name}/versions/{version}/verify"): "models.verify",
    ("POST", "/admin/deployments"): "deploy",
    ("POST", "/admin/deployments/{name}/{version}/undeploy"): "undeploy",
    ("POST", "/admin/evals"): "evals.start",
    ("PUT", "/admin/traffic/{name}"): "traffic.set",
    ("DELETE", "/admin/traffic/{name}"): "traffic.clear",
    ("POST", "/admin/rollouts"): "rollouts.start",
    ("POST", "/admin/rollouts/{name}/rollback"): "rollouts.rollback",
}


def _changing_routes(app: FastAPI) -> set[tuple[str, str]]:
    return {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if path.startswith("/admin") and method != "get"
    }


async def test_audit_rule1_every_changing_endpoint_has_an_action_name(app: FastAPI) -> None:
    assert _changing_routes(app) == set(ACTIONS)


async def test_audit_rule1_every_changing_endpoint_writes_exactly_one_entry(
    client: AsyncClient, anon: AsyncClient, engine: AsyncEngine
) -> None:
    seen = 0
    # Logout ends the session the others need, so it goes last.
    for (method, path), action in sorted(ACTIONS.items(), key=lambda kv: "logout" in kv[0][1]):
        real = path.replace("{key_id}", "00000000-0000-0000-0000-000000000000")
        for param in ("{name}", "{version}"):
            real = real.replace(param, "x")
        if action == "init":
            answer = await anon.request(method, real, json={}, headers=bearer(ADMIN_TOKEN))
        elif action == "login":
            answer = await anon.request(method, real, json={})
        else:
            answer = await client.request(method, real, json={})
        entries = await rows(engine)
        assert len(entries) == seen + 1, (path, entries[seen:])
        seen += 1
        last = entries[-1]
        assert (last["action"], last["status"]) == (action, answer.status_code), (path, last)


# ---- rule 2: logins, init and reset-admin ----


async def test_audit_rule2_logins_are_recorded(
    client: AsyncClient, anon: AsyncClient, engine: AsyncEngine
) -> None:
    await add_user(client, "ravi")
    await login(anon, "ravi", PASSWORD)
    for _ in range(5):
        await login(anon, "ravi", OTHER_PASSWORD)
    await login(anon, "ravi", PASSWORD)

    logins = [e for e in await rows(engine) if e["action"] == "login"]
    assert [(e["username"], e["role"], e["result"], e["status"]) for e in logins] == [
        ("ravi", "user", "ok", 200),
        *[("ravi", "user", "denied", 401)] * 5,
        ("ravi", "user", "denied", 429),
    ]


async def test_audit_rule2_init_is_recorded(anon: AsyncClient, engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE user_sessions, users"))
    body = {"username": "asha", "password": PASSWORD}
    await anon.post("/admin/init", json=body, headers=bearer(ADMIN_TOKEN))
    await anon.post("/admin/init", json=body, headers=bearer(ADMIN_TOKEN))

    entries = await rows(engine)
    assert [(e["username"], e["role"]) for e in entries] == [("(admin token)", "setup")] * 2
    assert summary(entries) == [
        ("(admin token)", "init", "asha", "ok", 201),
        ("(admin token)", "init", "asha", "failed", 409),
    ]


def _reset_admin(url: str, name: str, password: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "controlplane.features.users.reset_admin", name],
        input=password + "\n",
        capture_output=True,
        text=True,
        env={**os.environ, "CONTROLPLANE_DATABASE_URL": url, "OFFSERVE_RESET_BY": "hp"},
        timeout=60,
    )


async def test_audit_rule2_reset_admin_is_recorded(
    client: AsyncClient, engine: AsyncEngine, app_database_url: str
) -> None:
    done = await asyncio.to_thread(_reset_admin, app_database_url, "tester", OTHER_PASSWORD)
    refused = await asyncio.to_thread(_reset_admin, app_database_url, "ghost", OTHER_PASSWORD)

    assert (done.returncode, refused.returncode) == (0, 1)
    entries = await rows(engine)
    assert [(e["username"], e["role"]) for e in entries] == [("local:hp", "local")] * 2
    assert summary(entries) == [
        ("local:hp", "users.reset-admin", "tester", "ok", None),
        ("local:hp", "users.reset-admin", "ghost", "failed", None),
    ]
    assert entries[1]["details"]["error"] == "user 'ghost' does not exist"


# ---- rule 3: reads are not recorded, refused reads are ----


async def test_audit_rule3_reads_are_not_recorded_but_refused_reads_are(
    client: AsyncClient, viewer: AsyncClient, engine: AsyncEngine
) -> None:
    for path in ("/admin/teams", "/admin/keys", "/admin/models", "/admin/users"):
        assert (await client.get(path)).status_code == 200
    assert (await viewer.get("/admin/models")).status_code == 200
    refused = await viewer.get("/admin/keys")

    assert refused.status_code == 403
    assert summary(await rows(engine)) == [("viewer", "read", "/admin/keys", "denied", 403)]


# ---- rule 4: no token or an unknown token ----


async def test_audit_rule4_requests_without_a_login_are_not_recorded(
    anon: AsyncClient, engine: AsyncEngine
) -> None:
    for headers in ({}, bearer("unknown"), bearer(ADMIN_TOKEN)):
        assert (
            await anon.post("/admin/teams", json={"name": "a"}, headers=headers)
        ).status_code == 401
    body = {"username": "x", "password": PASSWORD}
    assert (await anon.post("/admin/init", json=body, headers=bearer("wrong"))).status_code == 401

    assert await rows(engine) == []


# ---- rules 5 and 6: the fields, and what details hold ----


async def test_audit_rule5_an_entry_has_all_its_fields(
    client: AsyncClient, engine: AsyncEngine, clock: FakeClock
) -> None:
    await create_team(client, "alpha")

    [entry] = await rows(engine)
    assert isinstance(entry["id"], int)
    assert entry["at"] == clock.now
    assert (entry["username"], entry["role"], entry["action"], entry["target"]) == (
        "tester",
        "admin",
        "teams.create",
        "alpha",
    )
    assert (entry["result"], entry["status"]) == ("ok", 201)


async def test_audit_rule6_details_hold_the_settings_and_the_error(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    await create_team(client, "alpha", burst=5)
    await client.post("/admin/teams", json={"name": "alpha"})
    await client.patch("/admin/teams/alpha", json={"refill_per_second": 0.5})

    created, duplicate, updated = await rows(engine)
    assert created["details"] == {"name": "alpha", "burst": 5}
    assert duplicate["details"]["error"] == "team 'alpha' already exists"
    assert updated["details"] == {"refill_per_second": 0.5}


async def test_audit_rule6_a_validation_error_is_stored_as_its_message(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    await client.post("/admin/teams", json={"name": "BAD NAME"})

    [entry] = await rows(engine)
    assert (entry["result"], entry["status"]) == ("failed", 422)
    assert "String should match pattern" in entry["details"]["error"]


# ---- rules 7 and 8: no secrets ----


async def test_audit_rule7_no_password_token_or_key_is_ever_stored(
    client: AsyncClient, anon: AsyncClient, engine: AsyncEngine
) -> None:
    await create_team(client, "alpha")
    await add_user(client, "ravi")
    session = (await login(anon, "ravi", PASSWORD)).json()["token"]
    ravi = bearer(session)
    await anon.post("/admin/passwd", json={"password": OTHER_PASSWORD}, headers=ravi)
    await login(anon, "ravi", PASSWORD)  # now wrong
    await client.post("/admin/users/ravi/reset-password", json={"password": PASSWORD})
    await anon.post(
        "/admin/init",
        json={"username": "x", "password": OTHER_PASSWORD},
        headers=bearer(ADMIN_TOKEN),
    )
    # Broken JSON that holds a password: the error must not keep it.
    await anon.post(
        "/admin/login",
        content=b'{"username": "ravi", "password": "' + OTHER_PASSWORD.encode(),
        headers={"Content-Type": "application/json"},
    )
    key = (await client.post("/admin/keys", json={"team": "alpha"})).json()
    await client.post("/admin/logout")

    stored = await dump(engine)
    for secret in (PASSWORD, OTHER_PASSWORD, ADMIN_TOKEN, SESSION_TOKEN, session, key["key"]):
        assert secret not in stored
    [created] = [e for e in await rows(engine) if e["action"] == "keys.create"]
    assert created["target"] == key["id"]
    assert created["details"]["prefix"] == key["prefix"]


async def test_audit_rule8_an_unknown_username_is_not_stored_as_typed(
    anon: AsyncClient, engine: AsyncEngine
) -> None:
    # Someone typed their password into the username field.
    await login(anon, PASSWORD, "whatever-was-typed-here")

    [entry] = await rows(engine)
    assert (entry["username"], entry["target"], entry["result"]) == (
        "(unknown user)",
        "(unknown user)",
        "denied",
    )
    assert PASSWORD not in await dump(engine)


# ---- rule 9: the action and its entry are saved together ----


async def test_audit_rule9_no_action_is_saved_without_its_entry(
    app: FastAPI, engine: AsyncEngine
) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("REVOKE INSERT ON audit_log FROM offserve_controlplane"))
    try:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(
            transport=transport, base_url="http://test", headers=bearer(SESSION_TOKEN)
        ) as c:
            answer = await c.post("/admin/teams", json={"name": "gamma"})
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("GRANT INSERT ON audit_log TO offserve_controlplane"))

    async with engine.connect() as conn:
        teams = await conn.scalar(text("SELECT count(*) FROM teams"))
    assert answer.status_code == 500
    assert teams == 0


# ---- rules 10 and 11: entries cannot be changed ----


async def test_audit_rule10_the_api_cannot_change_or_delete_entries(
    client: AsyncClient, app: FastAPI
) -> None:
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert (await client.request(method, "/admin/audit")).status_code == 405
    audit_paths = {p: m for p, m in app.openapi()["paths"].items() if p.startswith("/admin/audit")}
    assert {method for methods in audit_paths.values() for method in methods} == {"get"}


async def test_audit_rule11_the_control_plane_user_may_only_add_and_read(
    client: AsyncClient, app: FastAPI, app_dsn: str, gateway_dsn: str
) -> None:
    await create_team(client, "alpha")
    async with app.state.engine.connect() as conn:
        assert await conn.scalar(text("SELECT current_user")) == "offserve_controlplane"

    conn = await asyncpg.connect(app_dsn)
    try:
        assert await conn.fetchval("SELECT count(*) FROM audit_log") == 1
        for statement in (
            "UPDATE audit_log SET target = 'x'",
            "DELETE FROM audit_log",
            "TRUNCATE audit_log",
            "DROP TABLE audit_log",
            "ALTER TABLE teams ADD COLUMN evil int",
            "CREATE TABLE evil (x int)",
        ):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute(statement)
    finally:
        await conn.close()
    gateway = await asyncpg.connect(gateway_dsn)
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await gateway.fetch("SELECT * FROM audit_log")
    finally:
        await gateway.close()


# ---- rule 12: an existing database is upgraded by the migration ----


def test_audit_rule12_upgrade_creates_the_user_and_keeps_the_data(
    database_url: str, app_dsn: str
) -> None:
    # Sync test: Alembic's async env.py runs its own event loop.
    async def owner(*statements: str) -> list:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as conn:
                results = [await conn.execute(text(s)) for s in statements]
                return [r.scalar() if r.returns_rows else None for r in results]
        finally:
            await engine.dispose()

    async def as_app() -> tuple:
        conn = await asyncpg.connect(app_dsn)
        try:
            return (
                await conn.fetchval("SELECT count(*) FROM teams"),
                await conn.fetchval("SELECT count(*) FROM audit_log"),
            )
        finally:
            await conn.close()

    asyncio.run(owner("TRUNCATE audit_log, user_sessions, users, api_keys, teams CASCADE"))
    alembic("downgrade", "0008")
    try:
        roles = asyncio.run(
            owner(
                "SELECT count(*) FROM pg_roles WHERE rolname = 'offserve_controlplane'",
                "INSERT INTO teams (id, name, rate_limit_burst, rate_limit_per_second) "
                "VALUES (gen_random_uuid(), 'old', 1, 1) RETURNING 1",
            )
        )
    finally:
        alembic("upgrade", "head")
    assert roles == [0, 1]
    assert asyncio.run(as_app()) == (1, 0)
    asyncio.run(owner("TRUNCATE teams CASCADE"))


# ---- rules 13 to 15: the hash chain ----


def _expected_hash(prev_hash: str, entry: dict) -> str:
    """SHA-256 of the previous hash followed by the entry's contents as sorted, compact JSON."""
    content = json.dumps(
        {
            "id": entry["id"],
            "at": entry["at"].astimezone(UTC).isoformat(timespec="microseconds"),
            "username": entry["username"],
            "role": entry["role"],
            "action": entry["action"],
            "target": entry["target"],
            "result": entry["result"],
            "status": entry["status"],
            "details": entry["details"],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256((prev_hash + content).encode()).hexdigest()


async def test_audit_rule13_each_entry_hashes_the_previous_one(
    client: AsyncClient, viewer: AsyncClient, engine: AsyncEngine
) -> None:
    await create_team(client, "alpha", burst=3, refill_per_second=0.25)
    await client.post("/admin/teams", json={"name": "alpha"})
    await viewer.post("/admin/teams", json={"name": "ünïcode"})

    previous = GENESIS
    for entry in await rows(engine):
        assert entry["prev_hash"] == previous
        assert entry["hash"] == _expected_hash(previous, entry)
        previous = entry["hash"]


async def test_audit_rule13_entries_written_at_the_same_moment_line_up(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    await asyncio.gather(*(client.post("/admin/teams", json={"name": f"t{i}"}) for i in range(12)))

    entries = await rows(engine)
    assert len(entries) == 12
    assert [e["prev_hash"] for e in entries] == [GENESIS] + [e["hash"] for e in entries[:-1]]
    assert (await client.get("/admin/audit/verify")).json()["intact"] is True


async def test_audit_rule14_verify_reports_an_intact_chain(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    empty = (await client.get("/admin/audit/verify")).json()
    for name in ("a", "b", "c"):
        await create_team(client, name)

    answer = await client.get("/admin/audit/verify")

    assert empty == {"intact": True, "entries": 0, "last_hash": GENESIS}
    assert answer.json() == {
        "intact": True,
        "entries": 3,
        "last_hash": (await rows(engine))[-1]["hash"],
    }


@pytest.mark.parametrize(
    ("tamper", "broken_index"),
    [
        ("UPDATE audit_log SET target = 'evil' WHERE id = :id", 1),
        ("UPDATE audit_log SET details = '{}' WHERE id = :id", 1),
        ("UPDATE audit_log SET hash = repeat('a', 64) WHERE id = :id", 1),
        ("DELETE FROM audit_log WHERE id = :id", 2),
    ],
)
async def test_audit_rule15_verify_names_a_changed_or_removed_entry(
    client: AsyncClient, engine: AsyncEngine, tamper: str, broken_index: int
) -> None:
    for name in ("a", "b", "c", "d"):
        await create_team(client, name, burst=2)
    entries = await rows(engine)
    async with engine.begin() as conn:  # the database owner, as with psql
        await conn.execute(text(tamper), {"id": entries[1]["id"]})

    answer = (await client.get("/admin/audit/verify")).json()

    broken = entries[broken_index]
    assert answer["intact"] is False
    assert answer["broken_at"] == broken["id"]
    assert answer["broken_at_time"] == broken["at"].isoformat().replace("+00:00", "Z")


# ---- rules 16 and 17: reading ----


async def test_audit_rule16_list_is_newest_first_and_50_by_default(
    client: AsyncClient, engine: AsyncEngine
) -> None:
    for i in range(52):
        await create_team(client, f"t{i}")

    data = (await client.get("/admin/audit")).json()["data"]
    three = (await client.get("/admin/audit", params={"limit": 3})).json()["data"]

    assert len(data) == 50
    assert [e["target"] for e in three] == ["t51", "t50", "t49"]
    assert set(three[0]) == {
        "id",
        "at",
        "username",
        "role",
        "action",
        "target",
        "result",
        "status",
        "details",
    }
    for limit in (0, 1001):
        assert (await client.get("/admin/audit", params={"limit": limit})).status_code == 422


async def test_audit_rule16_list_filters_by_user_action_and_time(
    client: AsyncClient, viewer: AsyncClient, clock: FakeClock
) -> None:
    await create_team(client, "alpha")
    await viewer.post("/admin/teams", json={"name": "beta"})
    clock.advance(hours=2)
    await client.patch("/admin/teams/alpha", json={"burst": 3})
    since = (clock.now - timedelta(hours=1)).isoformat()

    def targets(answer) -> list[tuple[str, str]]:
        return [(e["action"], e["target"]) for e in answer.json()["data"]]

    assert targets(await client.get("/admin/audit", params={"user": "viewer"})) == [
        ("teams.create", "beta")
    ]
    assert targets(await client.get("/admin/audit", params={"action": "teams.update"})) == [
        ("teams.update", "alpha")
    ]
    assert targets(await client.get("/admin/audit", params={"since": since})) == [
        ("teams.update", "alpha")
    ]


async def test_audit_rule17_only_admins_read_it_and_reading_is_not_recorded(
    client: AsyncClient, viewer: AsyncClient, engine: AsyncEngine
) -> None:
    await create_team(client, "alpha")
    await client.get("/admin/audit")
    await client.get("/admin/audit/verify")
    before = len(await rows(engine))
    refused = await viewer.get("/admin/audit")

    assert before == 1
    assert refused.status_code == 403


async def test_audit_rule18_no_new_metrics(client: AsyncClient) -> None:
    await create_team(client, "alpha")
    page = (await client.get("/metrics")).text

    assert "audit" not in page


# ---- question 1: the platform's own rollout decisions, as user "system" ----


def _system(entries: list[dict]) -> list[tuple]:
    return [
        (e["action"], e["target"], e["result"])
        for e in entries
        if (e["username"], e["role"]) == ("system", "system")
    ]


async def test_audit_q1_eval_gate_pass_and_complete_are_recorded(
    client: AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
    clock: FakeClock,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    for _ in range(2):  # 10 % -> 50 % -> 100 %
        await reconcile()
        chats(gateway_metrics)
        clock.advance(seconds=STEP)
        await reconcile()
    clock.advance(seconds=6)
    await reconcile()
    assert (await rollout(client))["state"] == "complete"

    entries = await rows(engine)
    assert _system(entries) == [
        ("rollouts.gate-passed", f"{NAME}:2", "ok"),
        ("rollouts.complete", f"{NAME}:2", "ok"),
    ]
    passed = next(e for e in entries if e["action"] == "rollouts.gate-passed")
    assert passed["details"]["reason"].startswith("eval passed: 100.0")
    assert passed["status"] is None


async def test_audit_q1_eval_gate_failure_is_recorded(
    client: AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    driver,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    assert (await start(client)).status_code == 201
    await reconcile()
    wrong_answers(model_server, driver, "2", 8)
    await reconcile()
    await eval_idle(app)
    await reconcile()
    assert (await rollout(client))["state"] == "failed_eval"

    entries = await rows(engine)
    assert _system(entries) == [("rollouts.gate-failed", f"{NAME}:2", "failed")]
    [failed] = [e for e in entries if e["action"] == "rollouts.gate-failed"]
    assert "below the pass mark" in failed["details"]["reason"]


async def test_audit_q1_auto_rollback_is_recorded(
    client: AsyncClient,
    app: FastAPI,
    engine: AsyncEngine,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    driver,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    driver.kill(f"offserve-model-{NAME}-2")
    await reconcile()

    entries = await rows(engine)
    assert _system(entries)[-1] == ("rollouts.auto-rollback", f"{NAME}:2", "ok")
    [rolled] = [e for e in entries if e["action"] == "rollouts.auto-rollback"]
    assert rolled["details"]["reason"].startswith("auto rollback:")
    assert (await client.get("/admin/audit/verify")).json()["intact"] is True
