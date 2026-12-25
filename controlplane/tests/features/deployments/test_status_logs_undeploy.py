"""Status, logs and undeploy: rules 43 to 48 (sections H and I)."""

from pathlib import Path

from httpx import AsyncClient

from fakes.runtime import FakeClock, FakeDriver
from support import (
    deploy,
    deployment,
    register_cpu_model,
    register_gpu_model,
    state_of,
    undeploy,
)

NAME = "offserve-model-qwen3-0.6b-1"


async def test_rule_43_status_lists_every_deployment_with_its_columns(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await register_cpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await deploy(client, "qwen3-0.6b-gguf", "1")
    await reconcile()
    await undeploy(client, "qwen3-0.6b-gguf", "1")
    await reconcile()

    rows = (await client.get("/admin/deployments")).json()["data"]

    assert [(r["name"], r["engine"], r["state"]) for r in rows] == [
        ("qwen3-0.6b", "vllm", "ready"),
        ("qwen3-0.6b-gguf", "llamacpp", "stopped"),
    ]
    for row in rows:
        assert {"version", "restarts", "state_changed_at", "reason"} <= set(row)


async def test_rule_43_no_deployments_is_an_empty_list(client: AsyncClient) -> None:
    response = await client.get("/admin/deployments")
    assert response.status_code == 200
    assert response.json() == {"data": []}


async def test_rule_44_one_deployment_in_full_with_saved_lines_when_failed(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    driver.log_text = "loading weights\nCUDA out of memory"
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    for _ in range(3):
        await reconcile()
        driver.kill(NAME, exit_code=1)
        await reconcile()
        clock.advance(seconds=61)

    item = await deployment(client, "qwen3-0.6b", "1")

    assert item["state"] == "failed"
    assert (item["max_model_len"], item["gpu_share"]) == (2048, 0.6)
    assert item["saved_logs"] == "loading weights\nCUDA out of memory"


async def test_rule_45_logs_show_the_containers_last_lines(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    driver.log_text = "\n".join(f"line {i}" for i in range(1, 301))
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()

    default = (await client.get("/admin/deployments/qwen3-0.6b/1/logs")).json()
    five = (await client.get("/admin/deployments/qwen3-0.6b/1/logs?tail=5")).json()

    assert default["saved"] is False
    assert default["lines"].splitlines() == [f"line {i}" for i in range(201, 301)]
    assert five["lines"].splitlines() == [f"line {i}" for i in range(296, 301)]
    assert (await client.get("/admin/deployments/qwen3-0.6b/1/logs?tail=0")).status_code == 422


async def test_rule_45_logs_of_a_failed_deployment_are_the_saved_lines(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    driver.log_text = "boom"
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    for _ in range(3):
        await reconcile()
        driver.kill(NAME, exit_code=1)
        await reconcile()
        clock.advance(seconds=61)

    logs = (await client.get("/admin/deployments/qwen3-0.6b/1/logs")).json()

    assert logs == {"lines": "boom", "saved": True, "state": "failed"}


async def test_rule_45_logs_of_a_version_never_deployed_say_not_deployed(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await client.get("/admin/deployments/qwen3-0.6b/1/logs")

    assert response.status_code == 404
    assert response.json()["detail"] == "qwen3-0.6b:1 is not deployed"


async def test_rule_46_undeploy_stops_the_model(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await reconcile()

    response = await undeploy(client, "qwen3-0.6b", "1")
    draining = await state_of(client, "qwen3-0.6b", "1")
    # A ready model drains first (Phase 4 drain rules 1 and 4): idle, it stops after 5 s.
    clock.advance(seconds=5)
    await reconcile()

    assert response.status_code == 200
    assert response.json()["already_stopped"] is False
    assert response.json()["deployment"]["state"] == "draining"
    assert draining == "draining"
    assert await state_of(client, "qwen3-0.6b", "1") == "stopped"
    assert driver.names() == []


async def test_rule_46_undeploy_before_the_container_started(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")

    await undeploy(client, "qwen3-0.6b", "1")
    await reconcile()

    assert await state_of(client, "qwen3-0.6b", "1") == "stopped"
    assert driver.starts == []


async def test_rule_46_undeploy_a_failed_deployment_stops_it_at_once(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)

    response = await undeploy(client, "qwen3-0.6b", "1")

    assert response.json()["deployment"]["state"] == "stopped"


async def test_rule_48_undeploy_when_already_stopped_is_fine(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await undeploy(client, "qwen3-0.6b", "1")
    await reconcile()

    response = await undeploy(client, "qwen3-0.6b", "1")

    assert response.status_code == 200
    assert response.json()["already_stopped"] is True


async def test_rule_48_undeploy_a_version_never_deployed_is_404(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)

    response = await undeploy(client, "qwen3-0.6b", "1")

    assert response.status_code == 404
    assert response.json()["detail"] == "qwen3-0.6b:1 is not deployed"
