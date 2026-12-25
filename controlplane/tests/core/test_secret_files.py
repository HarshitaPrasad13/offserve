"""Phase 5 step 5: the control plane and its migrations read secrets from files (rules 5, 8).

Each test name says which approved step 5 rule it checks. In Compose the files are in
/run/secrets/; here they are in a temporary folder.
"""

import os
import subprocess
import sys
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from controlplane.core.config import DatabaseSettings, Settings

ADMIN = "file-admin-token-" + "a" * 32
ROUTES = "file-routes-token-" + "r" * 32
METRICS = "file-metrics-token-" + "m" * 32
DB_PASSWORD = "file-db-password-0123456789"
NO_PASSWORD_URL = "postgresql+asyncpg://offserve_controlplane@postgres:5432/offserve"


@pytest.fixture
def secret_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Only *_FILE settings, as in compose.yaml: no secret in the environment itself."""
    for name in ("ADMIN_TOKEN", "ROUTES_TOKEN", "METRICS_TOKEN", "DATABASE_PASSWORD"):
        monkeypatch.delenv(f"CONTROLPLANE_{name}", raising=False)
    files = {
        "admin_token": ADMIN,
        "routes_token": ROUTES,
        "metrics_token": METRICS,
        "controlplane_db_password": DB_PASSWORD,
    }
    for name, value in files.items():
        (tmp_path / name).write_text(value)
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", NO_PASSWORD_URL)
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN_FILE", str(tmp_path / "admin_token"))
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN_FILE", str(tmp_path / "routes_token"))
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN_FILE", str(tmp_path / "metrics_token"))
    monkeypatch.setenv(
        "CONTROLPLANE_DATABASE_PASSWORD_FILE", str(tmp_path / "controlplane_db_password")
    )
    return tmp_path


def test_step5_rule5_tokens_come_from_their_files(secret_files: Path) -> None:
    settings = Settings()

    assert settings.admin_token.get_secret_value() == ADMIN
    assert settings.routes_token.get_secret_value() == ROUTES
    assert settings.metrics_token.get_secret_value() == METRICS


def test_step5_rule5_the_database_password_is_added_to_the_address(secret_files: Path) -> None:
    for settings in (Settings(), DatabaseSettings()):  # the app, and migrations / reset-admin
        url = make_url(settings.database_url)
        assert (url.username, url.password, url.host, url.database) == (
            "offserve_controlplane",
            DB_PASSWORD,
            "postgres",
            "offserve",
        )


def test_step5_rule5_a_newline_at_the_end_of_a_file_is_ignored(secret_files: Path) -> None:
    (secret_files / "admin_token").write_text(ADMIN + "\n")

    assert Settings().admin_token.get_secret_value() == ADMIN


@pytest.mark.parametrize("problem", ["missing", "empty"])
def test_step5_rule8_an_unreadable_file_stops_the_start_and_names_the_file(
    secret_files: Path, problem: str
) -> None:
    path = secret_files / "routes_token"
    if problem == "missing":
        path.unlink()
    else:
        path.write_text("")

    with pytest.raises(ValueError) as raised:
        Settings()

    assert str(path) in str(raised.value)
    assert ROUTES not in str(raised.value)


def test_step5_rule8_a_too_short_token_in_a_file_is_refused_without_showing_it(
    secret_files: Path,
) -> None:
    (secret_files / "metrics_token").write_text("short-file-token")

    with pytest.raises(ValueError) as raised:
        Settings()

    assert "short-file-token" not in str(raised.value)


def test_step5_rule5_migrations_read_every_password_from_files(
    database_url: str, tmp_path: Path, app_dsn: str, gateway_dsn: str
) -> None:
    """The migrate service: its own (owner) password and the two it gives the database users,
    all from files. The values are the test suite's own, so nothing else changes."""
    owner = make_url(database_url)
    passwords = {
        "postgres_password": owner.password,
        "gateway_db_password": make_url(gateway_dsn).password,
        "controlplane_db_password": make_url(app_dsn).password,
    }
    for name, value in passwords.items():
        (tmp_path / name).write_text(value)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CONTROLPLANE_")}
    env |= {
        "CONTROLPLANE_DATABASE_URL": owner.set(password=None).render_as_string(),
        "CONTROLPLANE_DATABASE_PASSWORD_FILE": str(tmp_path / "postgres_password"),
        "CONTROLPLANE_GATEWAY_DB_PASSWORD_FILE": str(tmp_path / "gateway_db_password"),
        "CONTROLPLANE_APP_DB_PASSWORD_FILE": str(tmp_path / "controlplane_db_password"),
    }
    ini = str(Path(__file__).resolve().parents[2] / "alembic.ini")
    for action in (["downgrade", "base"], ["upgrade", "head"]):
        done = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", ini, *action],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        for value in passwords.values():
            assert value not in done.stdout + done.stderr

    async def logins_work() -> None:
        for dsn in (app_dsn, gateway_dsn):
            conn = await asyncpg.connect(dsn)
            await conn.close()

    import asyncio

    asyncio.run(logins_work())
