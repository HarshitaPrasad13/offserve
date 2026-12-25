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

    # Its own install (Phase 6 step 4 rule 1), so a running stack's control plane leaves these
    # containers alone.
    return DockerDriver(network, install="offserve-pytest", client=docker_client)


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


# ---- Phase 5 step 4: the internal model network (rules 1, 2, 6 and 7), on real Docker ----

# Prints one word per target: "open", or the error that stopped it.
PROBE = """
import json, socket, sys
def reach(host, port):
    try:
        socket.create_connection((host, port), timeout=4).close()
        return "open"
    except Exception as exc:
        return type(exc).__name__
def lookup(host):
    try:
        socket.getaddrinfo(host, 443)
        return "open"
    except Exception as exc:
        return type(exc).__name__
def check(target):
    if target.startswith("lookup:"):
        return lookup(target[len("lookup:"):])
    host, port = target.rsplit(":", 1)
    return reach(host, int(port))
print(json.dumps({target: check(target) for target in json.loads(sys.argv[1])}))
"""
INTERNET = ["1.1.1.1:443", "8.8.8.8:53", "lookup:example.com", "host.docker.internal:80"]


@pytest.fixture
def models_network(docker_client) -> Iterator[str]:
    """Like offserve_models: internal, so nothing on it reaches outside."""
    name = f"offserve-test-models-{uuid.uuid4().hex[:8]}"
    created = docker_client.networks.create(name, internal=True)
    yield name
    created.reload()
    for container in created.containers:
        container.remove(force=True)
    created.remove()


@pytest.fixture
def model_driver(models_network, docker_client, monkeypatch):
    """A running stack's control plane removes any container labelled offserve.managed that
    is not in its database, within 5 s. These tests' containers get another label instead."""
    from controlplane.runtime import docker_driver
    from controlplane.runtime.docker_driver import DockerDriver

    monkeypatch.setattr(docker_driver, "MANAGED_LABEL", "offserve.test-managed")

    return DockerDriver(models_network, client=docker_client)


def _probe(docker_client, targets: list[str], **network) -> dict[str, str]:
    """Run PROBE in a throwaway container: on a network, or inside another container's."""
    import json

    container = docker_client.containers.create(
        FAKE_ENGINE_IMAGE, ["python", "-c", PROBE, json.dumps(targets)], **network
    )
    try:
        container.start()
        container.wait(timeout=60)
        return json.loads(container.logs(stdout=True, stderr=False))
    finally:
        container.remove(force=True)


def _networks(docker_client, name: str) -> list[str]:
    container = docker_client.containers.get(name)
    return sorted(container.attrs["NetworkSettings"]["Networks"])


def _require_internet(docker_client, network: str) -> None:
    """The block only means something if the internet is reachable from a normal network."""
    seen = _probe(docker_client, ["1.1.1.1:443", "lookup:example.com"], network=network)
    if set(seen.values()) != {"open"}:
        pytest.fail("no internet here, so the block cannot be proven; turn Wi-Fi on")


async def _started_on(driver, docker_client, tmp_path) -> tuple[str, str, str]:
    deployment_id = str(uuid.uuid4())
    name = f"offserve-model-test-{deployment_id[:8]}"
    spec = _spec(tmp_path, name)
    await driver.start(deployment_id, spec)
    inside = {"network_mode": f"container:{docker_client.containers.get(name).id}"}
    for _ in range(20):  # the fake engine needs a moment to listen
        if _probe(docker_client, ["127.0.0.1:8000"], **inside) == {"127.0.0.1:8000": "open"}:
            break
        await asyncio.sleep(0.2)
    return deployment_id, name, spec.network_alias


async def test_step4_rule1_and_2_a_model_container_cannot_reach_the_internet(
    model_driver, models_network, network, docker_client, tmp_path
) -> None:
    _require_internet(docker_client, network)  # `network` is a normal one, with internet

    _, name, alias = await _started_on(model_driver, docker_client, tmp_path)
    container_id = docker_client.containers.get(name).id
    blocked = _probe(docker_client, INTERNET, network_mode=f"container:{container_id}")
    peer = _probe(docker_client, [f"{alias}:8000"], network=models_network)

    assert _networks(docker_client, name) == [models_network]
    assert "open" not in blocked.values(), blocked
    assert peer == {f"{alias}:8000": "open"}  # the gateway's side still reaches it


async def test_step4_rule6_a_container_connected_by_hand_is_moved_without_a_restart(
    model_driver, models_network, network, docker_client, tmp_path
) -> None:
    deployment_id, name, alias = await _started_on(model_driver, docker_client, tmp_path)
    docker_client.networks.get(network).connect(name)
    started_at = docker_client.containers.get(name).attrs["State"]["StartedAt"]

    moved = await model_driver.isolate(deployment_id)

    assert moved is not None
    assert (moved.container, moved.left, moved.network) == (name, (network,), models_network)
    assert _networks(docker_client, name) == [models_network]
    assert docker_client.containers.get(name).attrs["State"]["StartedAt"] == started_at
    assert _probe(docker_client, [f"{alias}:8000"], network=models_network) == {
        f"{alias}:8000": "open"
    }
    assert await model_driver.isolate(deployment_id) is None  # nothing left to move


async def test_step4_rule6_an_older_container_on_a_normal_network_keeps_its_name(
    model_driver, models_network, network, docker_client, tmp_path
) -> None:
    from controlplane.runtime.docker_driver import DockerDriver

    # Started the way it was before step 4: on a normal network.
    old_driver = DockerDriver(network, client=docker_client)
    deployment_id, name, alias = await _started_on(old_driver, docker_client, tmp_path)

    moved = await model_driver.isolate(deployment_id)

    assert moved is not None and moved.left == (network,)
    assert _networks(docker_client, name) == [models_network]
    container_id = docker_client.containers.get(name).id
    assert (
        "open"
        not in _probe(docker_client, INTERNET, network_mode=f"container:{container_id}").values()
    )
    assert _probe(docker_client, [f"{alias}:8000"], network=models_network) == {
        f"{alias}:8000": "open"
    }


async def test_step4_rule7_a_missing_network_fails_the_start_and_names_it(
    docker_client, tmp_path
) -> None:
    from controlplane.runtime.docker_driver import DockerDriver

    missing = f"offserve-test-missing-{uuid.uuid4().hex[:8]}"
    name = f"x-{uuid.uuid4().hex[:8]}"

    with pytest.raises(StartFailed) as raised:
        await DockerDriver(missing, client=docker_client).start(
            str(uuid.uuid4()), _spec(tmp_path, name)
        )

    assert str(raised.value) == f"network {missing} not found; run ./dev.sh up"
    assert not docker_client.containers.list(all=True, filters={"name": name})


# ---- Phase 5 step 5 rule 20: model containers run as 10001, read-only, without privileges ----


async def test_step5_rule20_a_hardened_model_container_runs_as_10001_and_cannot_write(
    model_driver, models_network, docker_client, tmp_path
) -> None:
    from dataclasses import replace

    deployment_id = str(uuid.uuid4())
    name = f"offserve-model-test-{deployment_id[:8]}"
    spec = replace(
        _spec(tmp_path, name),
        user="10001:10001",
        read_only=True,
        tmpfs=("/tmp",),
        no_new_privileges=True,
        cap_drop=("ALL",),
    )
    await model_driver.start(deployment_id, spec)
    container = docker_client.containers.get(name)

    def run(command: str) -> tuple[int, str]:
        code, output = container.exec_run(["sh", "-c", command])
        return code, output.decode().strip()

    assert run("id -u")[1] == "10001"
    assert run("touch /written-to-root")[0] != 0
    assert run("touch /tmp/scratch && echo ok") == (0, "ok")
    status = dict(
        line.split(":\t", 1) for line in run("cat /proc/1/status")[1].splitlines() if ":\t" in line
    )
    assert status["NoNewPrivs"] == "1"
    assert int(status["CapEff"], 16) == 0
    inside = {"network_mode": f"container:{container.id}"}
    for _ in range(20):
        if _probe(docker_client, ["127.0.0.1:8000"], **inside) == {"127.0.0.1:8000": "open"}:
            break
        await asyncio.sleep(0.2)
    assert _probe(docker_client, ["127.0.0.1:8000"], **inside) == {"127.0.0.1:8000": "open"}
