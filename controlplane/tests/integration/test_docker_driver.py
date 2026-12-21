"""The Docker driver against a real Docker, with a tiny fake engine instead of vLLM.

Needs Docker and OFFSERVE_DOCKER_TESTS=1, so normal test runs (and CI) skip it:
    OFFSERVE_DOCKER_TESTS=1 uv run pytest tests/integration
"""

import asyncio
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from controlplane.runtime.driver import ContainerSpec, Mount, StartFailed

pytestmark = pytest.mark.skipif(
    os.environ.get("OFFSERVE_DOCKER_TESTS") != "1", reason="set OFFSERVE_DOCKER_TESTS=1"
)

FAKE_ENGINE_IMAGE = "python:3.12.16-slim-bookworm"
# A model server stand-in: prints a log line, answers /health, and can be told to exit.
FAKE_ENGINE = """
import http.server, sys
print("fake engine loading", flush=True)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()
http.server.HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
"""


@pytest.fixture
def docker_client():
    import docker

    client = docker.from_env()
    yield client
    client.close()


@pytest.fixture
def network(docker_client) -> Iterator[str]:
    name = f"offserve-test-{uuid.uuid4().hex[:8]}"
    created = docker_client.networks.create(name)
    yield name
    created.reload()
    for container in created.containers:
        container.remove(force=True)
    created.remove()


@pytest.fixture
def driver(network, docker_client):
    from controlplane.runtime.docker_driver import DockerDriver

    return DockerDriver(network, client=docker_client)


def _spec(tmp_path: Path, name: str) -> ContainerSpec:
    (tmp_path / "weights.bin").write_text("x")
    return ContainerSpec(
        name=name,
        image=FAKE_ENGINE_IMAGE,
        command=("python", "-c", FAKE_ENGINE),
        environment={"HF_HUB_OFFLINE": "1"},
        mounts=(Mount(source=str(tmp_path), target="/model"),),
        network_alias=f"alias-{name}",
    )


async def test_start_inspect_logs_kill_and_remove(driver, docker_client, tmp_path) -> None:
    deployment_id = str(uuid.uuid4())
    name = f"offserve-model-test-{deployment_id[:8]}"

    await driver.start(deployment_id, _spec(tmp_path, name))
    container = docker_client.containers.get(name)
    status = await driver.inspect(deployment_id)
    container.reload()

    assert status is not None and status.running
    assert container.labels["offserve.managed"] == "true"
    assert container.labels["offserve.deployment-id"] == deployment_id
    # Rule 63: nothing is published on the host.
    assert not container.attrs["HostConfig"].get("PortBindings")
    # Rule 64: the model files are read-only inside the container.
    [mount] = container.attrs["Mounts"]
    assert (mount["Destination"], mount["RW"]) == ("/model", False)
    assert deployment_id in await driver.managed_deployment_ids()

    for _ in range(50):
        logs = await driver.logs(deployment_id, 50)
        if logs and "fake engine loading" in logs:
            break
        await asyncio.sleep(0.1)
    assert "fake engine loading" in logs

    container.kill()  # what `docker kill` does
    status = await driver.inspect(deployment_id)
    assert status is not None and not status.running and status.exit_code == 137

    await driver.remove(deployment_id)
    assert await driver.inspect(deployment_id) is None
    assert await driver.logs(deployment_id, 50) is None
    await driver.remove(deployment_id)  # removing again is fine


async def test_missing_image_says_how_to_load_it(driver, tmp_path) -> None:
    spec = ContainerSpec(
        name=f"x-{uuid.uuid4().hex[:8]}", image="offserve/does-not-exist:0", command=()
    )

    with pytest.raises(StartFailed) as raised:
        await driver.start(str(uuid.uuid4()), spec)

    assert str(raised.value) == (
        "image offserve/does-not-exist:0 is not on this machine; load it first with: "
        "docker pull offserve/does-not-exist:0"
    )


async def test_a_missing_image_is_never_downloaded(driver, docker_client) -> None:
    """The platform runs offline: a real image that is not here must not be pulled."""
    import docker.errors

    image = "busybox:1.36.1"
    with pytest.raises(docker.errors.ImageNotFound):
        docker_client.images.get(image)

    with pytest.raises(StartFailed):
        await driver.start(str(uuid.uuid4()), ContainerSpec(f"x-{uuid.uuid4().hex[:8]}", image, ()))

    with pytest.raises(docker.errors.ImageNotFound):
        docker_client.images.get(image)
