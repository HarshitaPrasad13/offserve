"""Phase 4 step 1: draining. Each test name starts with the number of the approved drain rule
it checks. "Busy" is what the model server says it is working on: running plus queued requests.
"""

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from fakes.runtime import FakeBusy, FakeClock, FakeDriver
from support import (
    METRICS_HEADERS,
    SESSION_TOKEN,
    deploy,
    deployment,
    register_cpu_model,
    register_gpu_model,
    routes,
    state_of,
    undeploy,
)

GPU, CPU = "qwen3-0.6b", "qwen3-0.6b-gguf"
CPU_CONTAINER = "offserve-model-qwen3-0.6b-gguf-1"


async def _ready(client: AsyncClient, models_dir: Path, reconcile, name: str = CPU, **opts):
    if name == CPU:
        await register_cpu_model(client, models_dir)
    else:
        await register_gpu_model(client, models_dir)
    assert (await deploy(client, name, "1", **opts)).status_code == 201
    await reconcile()
    await reconcile()
    assert await state_of(client, name, "1") == "ready"


# ---- rule 1: undeploying a ready deployment drains it first ----


async def test_drain_rule1_undeploy_of_a_ready_deployment_moves_it_to_draining(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)

    response = await undeploy(client, CPU, "1")

    assert response.status_code == 200
    assert response.json()["already_stopped"] is False
    assert response.json()["deployment"]["state"] == "draining"
    assert response.json()["drain_timeout_seconds"] == 60
    listed = (await client.get("/admin/deployments")).json()["data"]
    assert [(d["name"], d["state"]) for d in listed] == [(CPU, "draining")]
    assert driver.names() == [CPU_CONTAINER]


# ---- rule 2: no new requests go to a draining copy ----


async def test_drain_rule2_a_draining_model_leaves_the_route_list(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)

    await undeploy(client, CPU, "1")

    assert await state_of(client, CPU, "1") == "draining"
    assert await routes(client) == []


async def test_drain_rule2_other_ready_version_of_the_same_name_keeps_its_traffic(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_cpu_model(client, models_dir, version="1")
    await register_cpu_model(client, models_dir, version="2")
    await deploy(client, CPU, "1")
    await deploy(client, CPU, "2")
    await reconcile()
    await reconcile()

    await undeploy(client, CPU, "1")

    [route] = await routes(client)
    assert route["state"] == "ready"
    assert [c["version"] for c in route["ready"]] == ["2"]


# ---- rules 3 and 4: wait for running requests, at least 5 s, then stop ----


async def test_drain_rule3_container_is_kept_while_requests_are_running(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    busy: FakeBusy,
    clock: FakeClock,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = 2
    await undeploy(client, CPU, "1")

    for _ in range(5):
        clock.advance(seconds=10)
        await reconcile()

    assert await state_of(client, CPU, "1") == "draining"
    assert driver.names() == [CPU_CONTAINER]


async def test_drain_rule4_idle_model_stops_only_after_5_seconds(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    clock: FakeClock,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    await undeploy(client, CPU, "1")

    await reconcile()
    at_0s = await state_of(client, CPU, "1")
    clock.advance(seconds=4.9)
    await reconcile()
    at_4_9s = await state_of(client, CPU, "1")
    clock.advance(seconds=0.1)
    await reconcile()

    assert (at_0s, at_4_9s) == ("draining", "draining")
    item = await deployment(client, CPU, "1")
    assert item["state"] == "stopped"
    assert item["reason"] is None
    assert driver.names() == []


async def test_drain_rule4_stops_once_the_last_request_finishes(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    busy: FakeBusy,
    clock: FakeClock,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = 1
    await undeploy(client, CPU, "1")
    clock.advance(seconds=20)
    await reconcile()
    still = await state_of(client, CPU, "1")

    busy.count = 0
    clock.advance(seconds=5)
    await reconcile()

    assert still == "draining"
    assert await state_of(client, CPU, "1") == "stopped"
    assert driver.names() == []


# ---- rule 5: the model server itself says how busy it is ----


async def test_drain_rule5_llamacpp_is_asked_for_processing_and_deferred_requests(
    client: AsyncClient, models_dir: Path, busy: FakeBusy, clock: FakeClock, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)
    await undeploy(client, CPU, "1")
    clock.advance(seconds=5)

    await reconcile()

    [(url, names)] = busy.asked
    assert url.startswith("http://offserve-model-") and url.endswith(":8080/metrics")
    assert names == ("llamacpp:requests_processing", "llamacpp:requests_deferred")


async def test_drain_rule5_llamacpp_is_started_with_its_metrics_page(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)

    _, container = driver.by_name(CPU_CONTAINER)

    assert "--metrics" in container.spec.command


async def test_drain_rule5_vllm_is_asked_for_running_and_waiting_requests(
    client: AsyncClient, models_dir: Path, busy: FakeBusy, clock: FakeClock, reconcile
) -> None:
    await _ready(client, models_dir, reconcile, name=GPU)
    await undeploy(client, GPU, "1")
    clock.advance(seconds=5)

    await reconcile()

    [(url, names)] = busy.asked
    assert url.endswith(":8000/metrics")
    assert names == ("vllm:num_requests_running", "vllm:num_requests_waiting")


# ---- rule 6: the time limit ----


async def test_drain_rule6_stopped_at_60_seconds_with_the_reason(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    busy: FakeBusy,
    clock: FakeClock,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = 2
    await undeploy(client, CPU, "1")
    clock.advance(seconds=59.9)
    await reconcile()
    before = await state_of(client, CPU, "1")

    clock.advance(seconds=0.1)
    await reconcile()

    assert before == "draining"
    item = await deployment(client, CPU, "1")
    assert item["state"] == "stopped"
    assert item["reason"] == "stopped after the 60 s drain limit with 2 request(s) still running"
    assert driver.names() == []


async def test_drain_rule6_the_limit_is_a_setting(
    make_app: Callable[..., FastAPI],
    models_dir: Path,
    busy: FakeBusy,
    clock: FakeClock,
) -> None:
    app = make_app(drain_timeout_seconds=30)
    transport = ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {SESSION_TOKEN}"}
    async with AsyncClient(transport=transport, base_url="http://t", headers=headers) as client:
        reconcile = app.state.reconciler.tick
        await _ready(client, models_dir, reconcile)
        busy.count = 1
        response = await undeploy(client, CPU, "1")
        clock.advance(seconds=30)
        await reconcile()

        assert response.json()["drain_timeout_seconds"] == 30
        item = await deployment(client, CPU, "1")
        assert item["state"] == "stopped"
        assert item["reason"] == (
            "stopped after the 30 s drain limit with 1 request(s) still running"
        )
    await app.state.engine.dispose()


async def test_drain_rule6_limit_0_stops_at_once(
    make_app: Callable[..., FastAPI], models_dir: Path, busy: FakeBusy, driver: FakeDriver
) -> None:
    app = make_app(drain_timeout_seconds=0)
    transport = ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {SESSION_TOKEN}"}
    async with AsyncClient(transport=transport, base_url="http://t", headers=headers) as client:
        reconcile = app.state.reconciler.tick
        await _ready(client, models_dir, reconcile)
        busy.count = 3
        await undeploy(client, CPU, "1")

        await reconcile()

        assert await state_of(client, CPU, "1") == "stopped"
        assert driver.names() == []
    await app.state.engine.dispose()


# ---- rule 7: a server that does not say how busy it is gets the full time ----


async def test_drain_rule7_no_answer_waits_for_the_whole_limit(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    busy: FakeBusy,
    clock: FakeClock,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = None
    await undeploy(client, CPU, "1")
    clock.advance(seconds=59)
    await reconcile()
    before = await state_of(client, CPU, "1")

    clock.advance(seconds=1)
    await reconcile()

    assert before == "draining"
    item = await deployment(client, CPU, "1")
    assert item["state"] == "stopped"
    assert item["reason"] == (
        "stopped after the 60 s drain limit; the model server did not say whether "
        "requests were still running"
    )
    assert driver.names() == []


# ---- rule 8: a container that exits while draining is simply stopped ----


async def test_drain_rule8_container_exit_while_draining_is_not_a_crash(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    busy: FakeBusy,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = 1
    await undeploy(client, CPU, "1")
    starts_before = len(driver.starts)

    driver.kill(CPU_CONTAINER)
    await reconcile()

    item = await deployment(client, CPU, "1")
    assert (item["state"], item["restarts"]) == ("stopped", 0)
    assert len(driver.starts) == starts_before
    assert driver.names() == []
    metrics = (await client.get("/metrics", headers=METRICS_HEADERS)).text
    assert f'controlplane_restarts_total{{model="{CPU}"}} 0.0' in metrics


# ---- rule 9: nothing to drain, or already draining ----


async def test_drain_rule9_pending_skips_draining(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_cpu_model(client, models_dir)
    await deploy(client, CPU, "1")

    response = await undeploy(client, CPU, "1")
    await reconcile()

    assert response.json()["deployment"]["state"] == "stopping"
    assert await state_of(client, CPU, "1") == "stopped"
    assert driver.names() == []


async def test_drain_rule9_loading_skips_draining(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, probe, reconcile
) -> None:
    probe.healthy_all = False
    await register_cpu_model(client, models_dir)
    await deploy(client, CPU, "1")
    await reconcile()
    assert await state_of(client, CPU, "1") == "loading"

    response = await undeploy(client, CPU, "1")
    await reconcile()

    assert response.json()["deployment"]["state"] == "stopping"
    assert await state_of(client, CPU, "1") == "stopped"
    assert driver.names() == []


async def test_drain_rule9_restarting_skips_draining(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_cpu_model(client, models_dir)
    await deploy(client, CPU, "1")
    driver.next_start_error = "boom"
    await reconcile()
    assert await state_of(client, CPU, "1") == "restarting"

    response = await undeploy(client, CPU, "1")
    await reconcile()

    assert response.json()["deployment"]["state"] == "stopping"
    assert await state_of(client, CPU, "1") == "stopped"


async def test_drain_rule9_undeploy_again_while_draining_changes_nothing(
    client: AsyncClient, models_dir: Path, busy: FakeBusy, clock: FakeClock, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = 1
    first = await undeploy(client, CPU, "1")
    clock.advance(seconds=30)

    again = await undeploy(client, CPU, "1")
    clock.advance(seconds=30)
    await reconcile()

    assert again.status_code == 200
    assert again.json()["already_stopped"] is False
    assert again.json()["deployment"]["state"] == "draining"
    assert (
        again.json()["deployment"]["state_changed_at"]
        == first.json()["deployment"]["state_changed_at"]
    )
    # The limit still counts from the first undeploy: 60 s after it, it is stopped.
    assert await state_of(client, CPU, "1") == "stopped"


# ---- rule 10: deploying again while draining is refused ----


async def test_drain_rule10_deploy_while_draining_is_refused(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)
    await undeploy(client, CPU, "1")

    response = await deploy(client, CPU, "1")

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "qwen3-0.6b-gguf:1 is still draining; try again when it has stopped"
    )


# ---- rule 11: draining survives a control plane restart ----


async def test_drain_rule11_limit_counts_from_the_start_of_draining_across_a_restart(
    client: AsyncClient,
    models_dir: Path,
    make_app: Callable[..., FastAPI],
    driver: FakeDriver,
    busy: FakeBusy,
    clock: FakeClock,
    reconcile,
) -> None:
    await _ready(client, models_dir, reconcile)
    busy.count = 1
    await undeploy(client, CPU, "1")
    clock.advance(seconds=40)
    await reconcile()

    restarted = make_app()
    clock.advance(seconds=20)
    await restarted.state.reconciler.tick()
    await restarted.state.engine.dispose()

    item = await deployment(client, CPU, "1")
    assert item["state"] == "stopped"
    assert item["reason"] == "stopped after the 60 s drain limit with 1 request(s) still running"
    assert driver.names() == []


# ---- rule 12: a draining deployment still holds its memory ----


async def test_drain_rule12_draining_deployment_counts_in_the_fit_check(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_cpu_model(client, models_dir, name="a")
    await register_cpu_model(client, models_dir, name="b")
    # 16384 tokens = 1.75 GB of KV cache + 0.5 GB overhead + 0.5 GB llama.cpp prompt cache
    # = 2.75 GB each (shown as 2.8 GB); two need 5.5 GB.
    await deploy(client, "a", "1", max_model_len=16384)
    await reconcile()
    await reconcile()
    await undeploy(client, "a", "1")
    assert await state_of(client, "a", "1") == "draining"

    response = await deploy(client, "b", "1", max_model_len=16384)

    assert response.status_code == 422
    assert "(a:1 uses 2.8 GB)" in response.json()["detail"]


# ---- rule 14: the deployments gauge has an 8th state, draining ----


async def test_drain_rule14_deployments_gauge_shows_draining(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)
    await undeploy(client, CPU, "1")

    page = (await client.get("/metrics", headers=METRICS_HEADERS)).text

    lines = [line for line in page.splitlines() if line.startswith("controlplane_deployments{")]
    assert f'controlplane_deployments{{model="{CPU}",state="draining"}} 1.0' in lines
    assert len(lines) == 8


# ---- rules 15 and 16: the state the gateway is told when no copy is ready ----


async def test_drain_rule15_every_copy_failed_is_reported_as_failed(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await register_cpu_model(client, models_dir, version="1")
    await register_cpu_model(client, models_dir, version="2")
    await deploy(client, CPU, "1")
    await deploy(client, CPU, "2")
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)

    assert await routes(client) == [
        {"model": CPU, "state": "failed", "ready": [], "split": None, "canary": None}
    ]


async def test_drain_rule16_a_copy_still_coming_up_hides_a_failed_one(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    probe,
    clock: FakeClock,
    reconcile,
) -> None:
    await register_cpu_model(client, models_dir, version="1")
    await register_cpu_model(client, models_dir, version="2")
    await deploy(client, CPU, "1")
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)
    assert await state_of(client, CPU, "1") == "failed"
    driver.next_start_error = None
    probe.healthy_all = False
    await deploy(client, CPU, "2")
    await reconcile()

    assert await routes(client) == [
        {"model": CPU, "state": "loading", "ready": [], "split": None, "canary": None}
    ]
