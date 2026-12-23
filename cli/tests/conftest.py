from functools import partial

import httpx
import pytest

from platform_cli.core import client
from support import FakeControlPlane, save_login

CP_URL = "https://cp.test:8080"


@pytest.fixture(autouse=True)
def config_home(monkeypatch, tmp_path):
    """Never read or write the real login file of the person running the tests."""
    home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    monkeypatch.delenv("PLATFORM_ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("PLATFORM_URL", raising=False)
    return home


@pytest.fixture
def cp(monkeypatch, config_home) -> FakeControlPlane:
    """Route the CLI's HTTP calls to a fake control plane, already logged in to it."""
    fake = FakeControlPlane()
    save_login(config_home, CP_URL)
    monkeypatch.setenv("PLATFORM_URL", CP_URL + "/")
    transport = httpx.MockTransport(fake.handler)
    monkeypatch.setattr(client, "api_request", partial(client.api_request, transport=transport))
    return fake
