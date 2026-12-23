"""Phase 5 step 5: the gateway reads its secrets from files (rules 5 and 8).

Each test name says which approved step 5 rule it checks. In Compose the files are in
/run/secrets/; here they are in a temporary folder.
"""

import httpx
import pytest

from fakes.keys import fake_key_loader
from fakes.routes import FakeRoutes
from gateway.core.config import Settings
from gateway.main import create_app

ROUTES = "file-routes-token-" + "r" * 32
METRICS = "file-metrics-token-" + "m" * 32
DB_PASSWORD = "file-db-password-0123456789"


@pytest.fixture
def secret_files(tmp_path, monkeypatch):
    """Only the *_FILE settings, as in compose.yaml: no secret in the environment itself."""
    for name in ("GATEWAY_ROUTES_TOKEN", "GATEWAY_METRICS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    files = {"routes_token": ROUTES, "metrics_token": METRICS, "gateway_db_password": DB_PASSWORD}
    for name, value in files.items():
        (tmp_path / name).write_text(value)
    monkeypatch.setenv("GATEWAY_ROUTES_TOKEN_FILE", str(tmp_path / "routes_token"))
    monkeypatch.setenv("GATEWAY_METRICS_TOKEN_FILE", str(tmp_path / "metrics_token"))
    monkeypatch.setenv("GATEWAY_DATABASE_PASSWORD_FILE", str(tmp_path / "gateway_db_password"))
    monkeypatch.setenv(
        "GATEWAY_DATABASE_URL", "postgresql://offserve_gateway@postgres:5432/offserve"
    )
    return tmp_path


def test_step5_rule5_tokens_come_from_their_files(secret_files) -> None:
    settings = Settings()

    assert settings.routes_token.get_secret_value() == ROUTES
    assert settings.metrics_token.get_secret_value() == METRICS


def test_step5_rule5_the_database_password_is_added_to_the_address(secret_files) -> None:
    url = httpx.URL(Settings().database_url)

    assert (url.username, url.password, url.host, url.path) == (
        "offserve_gateway",
        DB_PASSWORD,
        "postgres",
        "/offserve",
    )


def test_step5_rule5_a_newline_at_the_end_of_a_file_is_ignored(secret_files) -> None:
    (secret_files / "routes_token").write_text(ROUTES + "\n")

    assert Settings().routes_token.get_secret_value() == ROUTES


async def test_step5_rule5_metrics_opens_with_the_token_from_the_file(secret_files) -> None:
    app = create_app(key_loader=fake_key_loader, route_loader=FakeRoutes([]))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gw") as client:
            ok = await client.get("/metrics", headers={"Authorization": f"Bearer {METRICS}"})
            refused = await client.get("/metrics", headers={"Authorization": f"Bearer {ROUTES}"})

    assert (ok.status_code, refused.status_code) == (200, 401)


@pytest.mark.parametrize("problem", ["missing", "empty"])
def test_step5_rule8_an_unreadable_file_stops_the_start_and_names_the_file(
    secret_files, problem
) -> None:
    path = secret_files / "metrics_token"
    if problem == "missing":
        path.unlink()
    else:
        path.write_text("")

    with pytest.raises(ValueError) as raised:
        Settings()

    assert str(path) in str(raised.value)
    assert METRICS not in str(raised.value)


def test_step5_rule8_a_too_short_token_in_a_file_is_refused_without_showing_it(
    secret_files,
) -> None:
    (secret_files / "routes_token").write_text("short-file-token")

    with pytest.raises(ValueError) as raised:
        Settings()

    assert "short-file-token" not in str(raised.value)
