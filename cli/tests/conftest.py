from functools import partial

import httpx
import pytest

from platform_cli.core import client
from support import TOKEN, FakeControlPlane


@pytest.fixture
def cp(monkeypatch) -> FakeControlPlane:
    """Route the CLI's HTTP calls to a fake control plane."""
    fake = FakeControlPlane()
    monkeypatch.setenv("PLATFORM_ADMIN_TOKEN", TOKEN)
    monkeypatch.setenv("PLATFORM_URL", "http://cp.test:8080/")
    transport = httpx.MockTransport(fake.handler)
    monkeypatch.setattr(client, "api_request", partial(client.api_request, transport=transport))
    return fake
