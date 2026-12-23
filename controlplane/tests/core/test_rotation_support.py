"""Phase 5 step 5: the parts of `./dev.sh rotate` that run inside the control plane image
(rules 13 and 16). Each test name says which approved step 5 rule it checks.
"""

import json
import os
import subprocess
import sys

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from controlplane.core.audit import verify
from controlplane.core.db import create_sessionmaker

NEW_PASSWORD = "0123456789abcdef" * 3
SECRETS = (
    "postgres_password",
    "gateway_db_password",
    "controlplane_db_password",
    "admin_token",
    "routes_token",
    "metrics_token",
    "grafana_admin_password",
)


def _run(module: str, *args: str, stdin: str = "", env: dict | None = None):
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        input=stdin,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        timeout=60,
    )


# ---- rule 13: the database only ever gets a SCRAM hash of a new password ----


async def test_step5_rule13_the_scram_hash_lets_the_password_log_in(
    engine: AsyncEngine, database_url: str
) -> None:
    done = _run("controlplane.core.scram", stdin=NEW_PASSWORD)
    verifier = done.stdout.strip()

    assert done.returncode == 0, done.stderr
    assert verifier.startswith("SCRAM-SHA-256$4096:")
    assert NEW_PASSWORD not in done.stdout + done.stderr
    async with engine.begin() as conn:
        await conn.execute(text("DROP ROLE IF EXISTS offserve_scram_test"))
        # As driver SQL: the hash has ":" in it, which text() would read as a parameter.
        await conn.exec_driver_sql(f"CREATE ROLE offserve_scram_test LOGIN PASSWORD '{verifier}'")
    dsn = make_url(database_url).set(
        drivername="postgresql", username="offserve_scram_test", password=NEW_PASSWORD
    )
    try:
        conn = await asyncpg.connect(dsn.render_as_string(hide_password=False))
        await conn.close()
        with pytest.raises(asyncpg.InvalidPasswordError):
            await asyncpg.connect(dsn.set(password="wrong").render_as_string(hide_password=False))
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP ROLE offserve_scram_test"))


def test_step5_rule13_each_hash_has_its_own_salt() -> None:
    first = _run("controlplane.core.scram", stdin=NEW_PASSWORD).stdout
    second = _run("controlplane.core.scram", stdin=NEW_PASSWORD).stdout

    assert first != second


def test_step5_rule13_an_empty_password_is_refused() -> None:
    done = _run("controlplane.core.scram", stdin="")

    assert done.returncode == 1
    assert done.stdout == ""


# ---- rule 16: each rotation is recorded, never with the value ----


async def test_step5_rule16_a_rotation_is_recorded_as_the_local_user(
    engine: AsyncEngine, app_database_url: str
) -> None:
    env = {"CONTROLPLANE_DATABASE_URL": app_database_url, "OFFSERVE_ROTATED_BY": "asha"}
    for name in SECRETS:
        done = _run("controlplane.features.audit.rotation", name, env=env)
        assert done.returncode == 0, done.stderr

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT username, role, action, target, result, details FROM audit_log "
                    "ORDER BY id"
                )
            )
        ).all()
    assert [r[:5] for r in rows] == [
        ("local:asha", "local", "secrets.rotate", name, "ok") for name in SECRETS
    ]
    assert all(json.dumps(r[5]) in ("null", "{}") for r in rows)
    async with create_sessionmaker(engine)() as session:
        count, _, broken = await verify(session)
    assert (count, broken) == (len(SECRETS), None)


async def test_step5_rule16_an_unknown_secret_name_is_refused(
    engine: AsyncEngine, app_database_url: str
) -> None:
    env = {"CONTROLPLANE_DATABASE_URL": app_database_url, "OFFSERVE_ROTATED_BY": "asha"}
    done = _run("controlplane.features.audit.rotation", "not_a_secret", env=env)

    assert done.returncode == 1
    assert "unknown secret not_a_secret" in done.stderr
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM audit_log"))).scalar() == 0


# ---- rule 15: after an interrupted rotation, keep whichever value the database accepts ----


async def test_step5_rule15_the_login_check_says_which_password_the_database_accepts(
    engine: AsyncEngine, database_url: str
) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DROP ROLE IF EXISTS offserve_login_test"))
        await conn.execute(text(f"CREATE ROLE offserve_login_test LOGIN PASSWORD '{NEW_PASSWORD}'"))
    # As in the migrate container: the owner's address, with no password in it.
    env = {
        "CONTROLPLANE_DATABASE_URL": make_url(database_url).set(password=None).render_as_string()
    }
    try:
        right = _run(
            "controlplane.core.db_login", "offserve_login_test", stdin=NEW_PASSWORD, env=env
        )
        wrong = _run("controlplane.core.db_login", "offserve_login_test", stdin="x" * 48, env=env)
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DROP ROLE offserve_login_test"))

    assert (right.returncode, wrong.returncode) == (0, 1), right.stderr + wrong.stderr
    assert NEW_PASSWORD not in right.stdout + right.stderr + wrong.stdout + wrong.stderr


def test_step5_rule15_the_login_check_fails_apart_when_the_database_cannot_be_reached() -> None:
    env = {"CONTROLPLANE_DATABASE_URL": "postgresql+asyncpg://offserve@127.0.0.1:1/offserve"}
    done = _run("controlplane.core.db_login", "offserve", stdin=NEW_PASSWORD, env=env)

    assert done.returncode == 2
    assert NEW_PASSWORD not in done.stdout + done.stderr


# ---- step 6 rule 21: rotating the TLS certificates or the CA is recorded the same way ----


async def test_step6_rule21_tls_and_ca_rotations_are_recorded(
    engine: AsyncEngine, app_database_url: str
) -> None:
    env = {"CONTROLPLANE_DATABASE_URL": app_database_url, "OFFSERVE_ROTATED_BY": "asha"}
    for name in ("tls", "ca"):
        done = _run("controlplane.features.audit.rotation", name, env=env)
        assert done.returncode == 0, done.stderr

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT username, action, target, result FROM audit_log ORDER BY id")
            )
        ).all()
    assert rows == [
        ("local:asha", "secrets.rotate", "tls", "ok"),
        ("local:asha", "secrets.rotate", "ca", "ok"),
    ]
