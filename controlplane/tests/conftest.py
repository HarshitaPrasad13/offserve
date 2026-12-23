"""Shared fixtures. Database tests need TEST_DATABASE_URL and are skipped without it."""

import os
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from controlplane.core.config import Settings
from controlplane.main import create_app
from fakes.gateway_metrics import FakeGatewayMetrics
from fakes.model_server import FakeModelServer
from fakes.runtime import FakeBusy, FakeClock, FakeDriver, FakeProbe
from support import METRICS_TOKEN, ROUTES_TOKEN, SESSION_TOKEN, alembic, seed_session

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
GATEWAY_DB_PASSWORD = "gateway-test-password"
# The control plane's own limited database user (Phase 5 step 2).
APP_DB_PASSWORD = "controlplane-test-password"
ADMIN_TOKEN = "test-admin-token-" + "x" * 32
HOST_MODELS_DIR = "/srv/models"
ALL_TABLES = ", ".join(
    (
        "audit_log",
        "user_sessions",
        "users",
        "rollouts",
        "traffic_splits",
        "eval_case_results",
        "eval_runs",
        "deployments",
        "model_files",
        "model_versions",
        "models",
        "api_keys",
        "teams",
    )
)


@pytest.fixture(scope="session")
def database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    os.environ["CONTROLPLANE_DATABASE_URL"] = TEST_DATABASE_URL
    os.environ["CONTROLPLANE_GATEWAY_DB_PASSWORD"] = GATEWAY_DB_PASSWORD
    os.environ["CONTROLPLANE_APP_DB_PASSWORD"] = APP_DB_PASSWORD
    alembic("downgrade", "base")
    alembic("upgrade", "head")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def gateway_dsn(database_url: str) -> str:
    """Plain asyncpg DSN for the read-only gateway role (same server and database)."""
    url = make_url(database_url).set(
        drivername="postgresql", username="offserve_gateway", password=GATEWAY_DB_PASSWORD
    )
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def app_database_url(database_url: str) -> str:
    """The URL the control plane itself uses: its limited user, as in compose.yaml. The tests'
    own `engine` keeps the owner's URL, to set up and look at the tables."""
    url = make_url(database_url).set(username="offserve_controlplane", password=APP_DB_PASSWORD)
    return url.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def app_dsn(app_database_url: str) -> str:
    """Plain asyncpg DSN for the control plane's database user."""
    return (
        make_url(app_database_url)
        .set(drivername="postgresql")
        .render_as_string(hide_password=False)
    )


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {ALL_TABLES}"))
        # Most tests talk to the API as this logged-in admin; test_users.py starts without it.
        await seed_session(conn, "tester", "admin", SESSION_TOKEN)
    yield engine
    await engine.dispose()


@pytest.fixture
def models_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "models"
    folder.mkdir()
    return folder


@pytest.fixture
def evals_dir(tmp_path: Path) -> Path:
    """The golden datasets folder; tests write their own datasets into it."""
    folder = tmp_path / "evals"
    folder.mkdir()
    return folder


@pytest.fixture
def model_server() -> FakeModelServer:
    """What the eval runner's chats reach instead of a real model server."""
    return FakeModelServer()


@pytest.fixture
def gateway_metrics() -> FakeGatewayMetrics:
    """The gateway's rollout numbers: 0 chats on each side unless a test adds some."""
    return FakeGatewayMetrics()


@pytest.fixture
def driver() -> FakeDriver:
    return FakeDriver()


@pytest.fixture
def probe() -> FakeProbe:
    return FakeProbe()


@pytest.fixture
def busy() -> FakeBusy:
    """Model servers report 0 requests in progress unless a test says otherwise."""
    return FakeBusy()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def settings(app_database_url: str, models_dir: Path, evals_dir: Path) -> Settings:
    return Settings(
        database_url=app_database_url,
        admin_token=ADMIN_TOKEN,
        routes_token=ROUTES_TOKEN,
        metrics_token=METRICS_TOKEN,
        models_dir=str(models_dir),
        evals_dir=str(evals_dir),
        host_models_dir=HOST_MODELS_DIR,
        reconcile_interval_seconds=0,
    )


@pytest.fixture
def make_app(
    engine: AsyncEngine,
    settings: Settings,
    driver: FakeDriver,
    probe: FakeProbe,
    busy: FakeBusy,
    model_server: FakeModelServer,
    clock: FakeClock,
    gateway_metrics: FakeGatewayMetrics,
) -> Callable[..., FastAPI]:
    """A new control plane on the same database and the same (fake) Docker, like a restart."""

    def make(**setting_overrides) -> FastAPI:
        app_settings = settings.model_copy(update=setting_overrides)
        return create_app(
            app_settings,
            driver=driver,
            probe=probe,
            busy_probe=busy,
            eval_asker=model_server,
            clock=clock,
            gateway_metrics=gateway_metrics,
        )

    return make


@pytest.fixture
async def app(make_app: Callable[..., FastAPI]) -> AsyncIterator[FastAPI]:
    app = make_app()
    yield app
    await app.state.engine.dispose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {SESSION_TOKEN}"}
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        yield c


@pytest.fixture
def reconcile(app: FastAPI) -> Callable[[], Awaitable[bool]]:
    """Run one pass of the deployment manager's loop, as the background task would."""
    return app.state.reconciler.tick
