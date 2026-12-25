"""Settings validation (no database)."""

import pytest
from pydantic import ValidationError

from controlplane.core.config import Settings


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", "r" * 32)
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", "m" * 32)
    settings = Settings()
    assert settings.default_burst == 20
    assert settings.default_refill_per_second == 2.0
    assert settings.admin_token.get_secret_value() == "a" * 32


def test_settings_require_admin_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.delenv("CONTROLPLANE_ADMIN_TOKEN", raising=False)
    with pytest.raises(ValidationError):
        Settings()


def test_settings_reject_short_admin_token_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "short-secret-token")
    with pytest.raises(ValidationError) as exc_info:
        Settings()
    assert "short-secret-token" not in str(exc_info.value)
