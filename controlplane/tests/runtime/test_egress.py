"""Phase 5 step 4: model containers stay on the internal model network (rules 2 and 6).

Each test name starts with the approved step 4 rule it checks. The real Docker side (rules 1,
2, 6 and 7 against real networks and containers) is in tests/integration/test_docker_driver.py.
"""

import logging
from pathlib import Path

import pytest
from httpx import AsyncClient

from controlplane.core.config import Settings
from fakes.runtime import MODEL_NETWORK, FakeDriver
from support import deploy, register_cpu_model, state_of

NAME = "offserve-model-qwen3-0.6b-gguf-1"
MOVED = "model container {name} was on network {network}; moved to offserve_models"


async def _ready(client: AsyncClient, models_dir: Path, reconcile) -> None:
    await register_cpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b-gguf", "1")
    await reconcile()
    await reconcile()
    assert await state_of(client, "qwen3-0.6b-gguf", "1") == "ready"


def test_step4_rule2_the_control_plane_starts_models_on_offserve_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTROLPLANE_DATABASE_URL", "postgresql+asyncpg://u:p@h/db")
    monkeypatch.setenv("CONTROLPLANE_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("CONTROLPLANE_ROUTES_TOKEN", "r" * 32)
    monkeypatch.setenv("CONTROLPLANE_METRICS_TOKEN", "m" * 32)
    monkeypatch.delenv("CONTROLPLANE_DOCKER_NETWORK", raising=False)

    assert Settings().docker_network == "offserve_models"


async def test_step4_rule6_a_container_on_another_network_is_moved_without_a_restart(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    reconcile,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _ready(client, models_dir, reconcile)
    driver.connect_by_hand(NAME, "offserve_default")
    starts = len(driver.starts)

    await reconcile()

    assert driver.by_name(NAME)[1].networks == [MODEL_NETWORK]
    assert len(driver.starts) == starts  # not restarted
    assert driver.by_name(NAME)[1].running
    assert await state_of(client, "qwen3-0.6b-gguf", "1") == "ready"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warnings] == [
        MOVED.format(name=NAME, network="offserve_default")
    ]


async def test_step4_rule6_each_other_network_gets_its_own_warning_once(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    reconcile,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _ready(client, models_dir, reconcile)
    driver.connect_by_hand(NAME, "offserve_default")
    driver.connect_by_hand(NAME, "bridge")

    await reconcile()
    await reconcile()  # already moved: nothing more to say

    messages = [r.getMessage() for r in caplog.records if "moved to" in r.getMessage()]
    assert messages == [
        MOVED.format(name=NAME, network="offserve_default"),
        MOVED.format(name=NAME, network="bridge"),
    ]


async def test_step4_rule6_a_container_on_the_model_network_only_is_left_alone(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    reconcile,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _ready(client, models_dir, reconcile)

    await reconcile()

    assert driver.by_name(NAME)[1].networks == [MODEL_NETWORK]
    assert not [r for r in caplog.records if "moved to" in r.getMessage()]
