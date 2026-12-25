"""What the gateway is told (rules 50 to 54, control plane side) and restarts (rules 59, 61)."""

from pathlib import Path

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text

from controlplane.features.deployments.reconciler import RECONCILER_LOCK_ID
from controlplane.runtime.driver import ContainerSpec
from fakes.runtime import FakeDriver, FakeProbe
from support import deploy, register_cpu_model, register_gpu_model, routes, state_of, undeploy


async def test_rule_50_routes_list_ready_copies_with_their_address(
    client: AsyncClient, models_dir: Path, probe: FakeProbe, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await register_cpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await deploy(client, "qwen3-0.6b-gguf", "1")
    await reconcile()
    loading = await routes(client)
    await reconcile()

    ready = await routes(client)

    assert {r["model"]: (r["state"], r["ready"]) for r in loading} == {
        "qwen3-0.6b": ("loading", []),
        "qwen3-0.6b-gguf": ("loading", []),
    }
    by_model = {r["model"]: r for r in ready}
    assert by_model["qwen3-0.6b"]["state"] == "ready"
    [gpu_copy] = by_model["qwen3-0.6b"]["ready"]
    [cpu_copy] = by_model["qwen3-0.6b-gguf"]["ready"]
    assert gpu_copy["version"] == "1"
    assert gpu_copy["url"].startswith("http://offserve-model-") and gpu_copy["url"].endswith(
        ":8000"
    )
    assert cpu_copy["url"].endswith(":8080")


async def test_rule_52_stopped_models_are_not_in_the_routes(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await register_gpu_model(client, models_dir, name="never-deployed")
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await undeploy(client, "qwen3-0.6b", "1")
    await reconcile()

    assert await routes(client) == []


async def test_rule_53_failed_models_stay_in_the_routes_with_their_state(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)

    assert await routes(client) == [
        {"model": "qwen3-0.6b", "state": "failed", "ready": [], "split": None, "canary": None}
    ]


async def test_rule_54_two_ready_versions_of_one_name_are_both_listed(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir, version="1")
    await register_gpu_model(client, models_dir, version="2")
    await deploy(client, "qwen3-0.6b", "1", gpu_share=0.45, max_model_len=512)
    await deploy(client, "qwen3-0.6b", "2", gpu_share=0.45, max_model_len=512)
    await reconcile()
    await reconcile()

    [route] = await routes(client)

    assert route["model"] == "qwen3-0.6b"
    assert sorted(c["version"] for c in route["ready"]) == ["1", "2"]
    assert len({c["url"] for c in route["ready"]}) == 2


async def test_rule_59_deployments_survive_a_restart_of_the_whole_stack(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    make_app,
    reconcile,
) -> None:
    await register_gpu_model(client, models_dir, name="running")
    await register_gpu_model(client, models_dir, name="stopped")
    await deploy(client, "running", "1", gpu_share=0.4)
    await deploy(client, "stopped", "1", gpu_share=0.4)
    await reconcile()
    await reconcile()
    await undeploy(client, "stopped", "1")
    await reconcile()

    # `./dev.sh down` removes every model container; `up` starts a new control plane.
    driver.containers.clear()
    restarted = make_app()
    try:
        # Each pass takes one step: missing -> pending -> loading -> ready.
        for _ in range(3):
            await restarted.state.reconciler.tick()
    finally:
        await restarted.state.engine.dispose()

    assert await state_of(client, "running", "1") == "ready"
    assert await state_of(client, "stopped", "1") == "stopped"
    assert driver.names() == ["offserve-model-running-1"]


async def test_rule_61_restarting_the_control_plane_keeps_models_running_without_duplicates(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, make_app, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    await reconcile()
    await reconcile()
    containers_before = dict(driver.containers)

    restarted: FastAPI = make_app()
    try:
        for _ in range(3):
            await restarted.state.reconciler.tick()
    finally:
        await restarted.state.engine.dispose()

    assert driver.containers == containers_before
    assert len(driver.starts) == 1
    assert await state_of(client, "qwen3-0.6b", "1") == "ready"
    assert len((await client.get("/admin/deployments")).json()["data"]) == 1


async def test_rule_61_two_control_planes_never_work_at_the_same_time(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, make_app, engine
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, "qwen3-0.6b", "1")
    other = make_app()
    async with engine.connect() as conn:
        # Another control plane is in the middle of a pass and holds the lock.
        await conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": RECONCILER_LOCK_ID})
        try:
            ran = await other.state.reconciler.tick()
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": RECONCILER_LOCK_ID})
            await other.state.engine.dispose()

    assert ran is False
    assert driver.starts == []


async def test_orphan_containers_of_deleted_models_are_removed(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await driver.start("00000000-0000-0000-0000-000000000000", ContainerSpec("old", "img", ()))

    await reconcile()

    assert driver.names() == []
