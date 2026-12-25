"""Two offserve installs on one Docker (Phase 6 step 4, rule 1), against a real Docker.

Each install's control plane may list, remove, restart and re-network only its own model
containers: those labelled offserve.install=<its project>, and for install `offserve` also the
containers started before that label existed (no offserve.install label at all).

Needs Docker and OFFSERVE_DOCKER_TESTS=1, like test_docker_driver.py:
    OFFSERVE_DOCKER_TESTS=1 uv run pytest tests/integration
These tests' containers carry a test label instead of offserve.managed, so a running stack's
control plane never touches them (and they never touch its containers).
"""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from controlplane.runtime.driver import ContainerSpec, Mount

pytestmark = pytest.mark.skipif(
    os.environ.get("OFFSERVE_DOCKER_TESTS") != "1", reason="set OFFSERVE_DOCKER_TESTS=1"
)

IMAGE = "python:3.12.16-slim-bookworm"
TEST_MANAGED = "offserve.test-managed"
SLEEP = ("python", "-c", "import time; time.sleep(600)")


@pytest.fixture
def docker_client():
    import docker

    client = docker.from_env()
    yield client
    client.close()


@pytest.fixture
def network(docker_client) -> Iterator[str]:
    name = f"offserve-test-{uuid.uuid4().hex[:8]}"
    created = docker_client.networks.create(name, internal=True)
    yield name
    created.reload()
    for container in created.containers:
        container.remove(force=True)
    created.remove()


@pytest.fixture
def other_network(docker_client) -> Iterator[str]:
    name = f"offserve-test-{uuid.uuid4().hex[:8]}"
    created = docker_client.networks.create(name, internal=True)
    yield name
    created.reload()
    for container in created.containers:
        container.remove(force=True)
    created.remove()


@pytest.fixture
def drivers(network, other_network, docker_client, monkeypatch):
    """(mine, theirs): install offserve-t on one network, install offserve on another."""
    from controlplane.runtime import docker_driver
    from controlplane.runtime.docker_driver import DockerDriver

    monkeypatch.setattr(docker_driver, "MANAGED_LABEL", TEST_MANAGED)
    mine = DockerDriver(network, install="offserve-t", client=docker_client)
    theirs = DockerDriver(other_network, install="offserve", client=docker_client)
    return mine, theirs


def _spec(tmp_path: Path, name: str) -> ContainerSpec:
    return ContainerSpec(
        name=name,
        image=IMAGE,
        command=SLEEP,
        environment={},
        mounts=(Mount(source=str(tmp_path), target="/model"),),
        network_alias=f"alias-{name}",
    )


def _state(docker_client, name: str) -> tuple[str, str, list[str]]:
    container = docker_client.containers.get(name)
    return (
        container.id,
        container.attrs["State"]["Status"],
        sorted(container.attrs["NetworkSettings"]["Networks"]),
    )


async def test_install_rule1_a_model_container_is_labelled_with_its_install(
    drivers, docker_client, tmp_path
) -> None:
    mine, _ = drivers
    deployment_id = str(uuid.uuid4())
    name = f"offserve-t-model-test-{deployment_id[:8]}"

    await mine.start(deployment_id, _spec(tmp_path, name))

    labels = docker_client.containers.get(name).labels
    assert labels["offserve.install"] == "offserve-t"
    assert deployment_id in await mine.managed_deployment_ids()


async def test_install_rule1_another_install_never_sees_removes_or_moves_my_container(
    drivers, network, docker_client, tmp_path
) -> None:
    mine, theirs = drivers
    deployment_id = str(uuid.uuid4())
    name = f"offserve-t-model-test-{deployment_id[:8]}"
    await mine.start(deployment_id, _spec(tmp_path, name))
    before = _state(docker_client, name)

    # What the other install's control plane does each pass, with my deployment unknown to it:
    assert deployment_id not in await theirs.managed_deployment_ids()
    await theirs.remove(deployment_id)  # orphan removal
    assert await theirs.isolate(deployment_id) is None  # keeping models on its own network
    assert await theirs.inspect(deployment_id) is None
    assert await theirs.logs(deployment_id, 10) is None

    assert _state(docker_client, name) == before
    assert before[1:] == ("running", [network])


async def test_install_rule1_containers_without_the_label_belong_to_install_offserve(
    drivers, other_network, docker_client
) -> None:
    mine, theirs = drivers
    deployment_id = str(uuid.uuid4())
    name = f"offserve-model-test-{deployment_id[:8]}"
    # Started the way containers were before rule 1: no offserve.install label.
    docker_client.containers.run(
        IMAGE,
        list(SLEEP),
        name=name,
        detach=True,
        network=other_network,
        labels={TEST_MANAGED: "true", "offserve.deployment-id": deployment_id},
    )
    before = _state(docker_client, name)

    assert deployment_id in await theirs.managed_deployment_ids()
    assert deployment_id not in await mine.managed_deployment_ids()
    await mine.remove(deployment_id)
    assert await mine.isolate(deployment_id) is None
    assert _state(docker_client, name) == before

    await theirs.remove(deployment_id)  # its own install may still remove it
    assert not docker_client.containers.list(all=True, filters={"name": name})
