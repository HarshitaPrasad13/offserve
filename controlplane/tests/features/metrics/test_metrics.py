"""Phase 3 step 6: control plane metrics (deployment states, restarts, the deployment loop).

Each test name starts with the number of the approved step 6 rule it checks. Metrics are read
from GET /metrics the way Prometheus reads them: without the admin token.
"""

from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from controlplane.features.deployments.reconciler import RECONCILER_LOCK_ID
from fakes.runtime import FakeClock, FakeDriver, FakeProbe
from support import (
    METRICS_HEADERS,
    SESSION_TOKEN,
    deploy,
    deployment,
    register_cpu_model,
    register_gpu_model,
    undeploy,
)

DEPLOYMENTS = "controlplane_deployments"
RESTARTS = "controlplane_restarts_total"
ERRORS = "controlplane_reconcile_errors_total"
DURATION = "controlplane_reconcile_duration_seconds"
# Phase 4 drain rule 14 added "draining" as an 8th state.
STATES = (
    "pending",
    "loading",
    "ready",
    "restarting",
    "failed",
    "draining",
    "stopping",
    "stopped",
)
GPU, CPU = "qwen3-0.6b", "qwen3-0.6b-gguf"
ADMIN_TOKEN = "test-admin-token-" + "x" * 32  # as in conftest.py
HOST_MODELS_DIR = "/srv/models"
UNREACHABLE_DB = "postgresql+asyncpg://offserve:wrong@127.0.0.1:1/offserve"


def samples(body: str) -> list:
    found = []
    for family in text_string_to_metric_families(body):
        for sample in family.samples:
            if sample.name.startswith("controlplane_") and not sample.name.endswith("_created"):
                found.append(sample)
    return found


async def scrape(client: AsyncClient) -> list:
    resp = await client.get("/metrics", headers=METRICS_HEADERS)
    assert resp.status_code == 200, resp.text
    return samples(resp.text)


def value(found: list, name: str, **labels) -> float | None:
    for sample in found:
        if sample.name == name and sample.labels == labels:
            return sample.value
    return None


def states_of(found: list, model: str) -> dict[str, float]:
    return {
        s.labels["state"]: s.value
        for s in found
        if s.name == DEPLOYMENTS and s.labels["model"] == model
    }


def only(state: str, count: float = 1) -> dict[str, float]:
    return {s: (count if s == state else 0) for s in STATES}


async def ready_model(client: AsyncClient, models_dir: Path, reconcile, name: str = GPU) -> None:
    if name == GPU:
        await register_gpu_model(client, models_dir)
    else:
        await register_cpu_model(client, models_dir)
    assert (await deploy(client, name, "1")).status_code in (200, 201)
    await reconcile()
    await reconcile()
    assert (await deployment(client, name, "1"))["state"] == "ready"


@pytest.fixture
async def open_client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """No admin token at all, like Prometheus."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


# ---- rule 1: GET /metrics, Prometheus text, no admin token ----


async def test_step6_rule1_metrics_without_admin_token(open_client: AsyncClient) -> None:
    resp = await open_client.get("/metrics", headers=METRICS_HEADERS)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    assert samples(resp.text)


# ---- rules 2 and 3: deployments per model and state, read from the database ----


async def test_step6_rule2_states_follow_the_deployment(
    client: AsyncClient, models_dir: Path, clock: FakeClock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, GPU, "1")
    assert states_of(await scrape(client), GPU) == only("pending")
    await reconcile()
    assert states_of(await scrape(client), GPU) == only("loading")
    await reconcile()
    assert states_of(await scrape(client), GPU) == only("ready")
    await undeploy(client, GPU, "1")
    assert states_of(await scrape(client), GPU) == only("draining")
    clock.advance(seconds=5)
    await reconcile()
    assert states_of(await scrape(client), GPU) == only("stopped")


async def test_step6_rule2_restarting_and_failed_states(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, GPU, "1")
    driver.next_start_error = "boom"
    await reconcile()
    assert states_of(await scrape(client), GPU) == only("restarting")
    for _ in range(2):
        clock.advance(seconds=61)
        await reconcile()
    assert states_of(await scrape(client), GPU) == only("failed")


async def test_step6_rule3_matches_platform_status_without_a_loop_pass(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    await undeploy(client, GPU, "1")  # changes the database only; no loop pass yet
    status = (await deployment(client, GPU, "1"))["state"]
    assert status == "draining"
    assert states_of(await scrape(client), GPU) == only(status)


async def test_step6_rule3_another_control_plane_sees_the_same_numbers(
    client: AsyncClient, models_dir: Path, make_app: Callable[..., FastAPI], reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    other = make_app()
    try:
        async with AsyncClient(transport=ASGITransport(app=other), base_url="http://t") as c:
            assert states_of(await scrape(c), GPU) == only("ready")
    finally:
        await other.state.engine.dispose()


# ---- rule 4: all 8 states (7, plus draining from Phase 4) for a model with a deployment,
# nothing for one without ----


async def test_step6_rule4_all_states_with_zeros(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    found = await scrape(client)
    assert sorted(states_of(found, GPU)) == sorted(STATES)
    assert sum(states_of(found, GPU).values()) == 1


async def test_step6_rule4_model_without_deployment_shows_nothing(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_cpu_model(client, models_dir)  # registered, never deployed
    found = await scrape(client)
    assert not [s for s in found if s.name in (DEPLOYMENTS, RESTARTS)]
    await ready_model(client, models_dir, reconcile)
    found = await scrape(client)
    assert {s.labels["model"] for s in found if s.name == DEPLOYMENTS} == {GPU}


# ---- rule 5: restarts = crashes the loop counts ----


async def test_step6_rule5_container_exit_counts(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    driver.kill(driver.names()[0])
    await reconcile()
    assert value(await scrape(client), RESTARTS, model=GPU) == 1
    assert (await deployment(client, GPU, "1"))["restarts"] == 1


async def test_step6_rule5_failed_start_counts(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, GPU, "1")
    driver.next_start_error = "boom"
    await reconcile()
    assert value(await scrape(client), RESTARTS, model=GPU) == 1


async def test_step6_rule5_not_ready_in_10_minutes_counts(
    client: AsyncClient, models_dir: Path, probe: FakeProbe, clock: FakeClock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, GPU, "1")
    probe.healthy_all = False
    await reconcile()
    clock.advance(minutes=10, seconds=1)
    await reconcile()
    assert value(await scrape(client), RESTARTS, model=GPU) == 1


async def test_step6_rule5_container_removed_from_outside_does_not_count(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    driver.remove_by_hand(driver.names()[0])
    await reconcile()
    assert (await deployment(client, GPU, "1"))["state"] == "pending"
    assert value(await scrape(client), RESTARTS, model=GPU) == 0


# ---- rule 6: never back to 0 on a new deploy; 0 again after a control plane restart ----


async def test_step6_rule6_new_deploy_does_not_reset_the_counter(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, GPU, "1")
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)
    assert (await deployment(client, GPU, "1"))["state"] == "failed"
    driver.next_start_error = None
    assert (await deploy(client, GPU, "1")).status_code in (200, 201)
    assert (await deployment(client, GPU, "1"))["restarts"] == 0
    assert value(await scrape(client), RESTARTS, model=GPU) == 3


async def test_step6_rule6_control_plane_restart_starts_at_zero(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    make_app: Callable[..., FastAPI],
    reconcile,
) -> None:
    await ready_model(client, models_dir, reconcile)
    driver.kill(driver.names()[0])
    await reconcile()
    restarted = make_app()
    try:
        async with AsyncClient(transport=ASGITransport(app=restarted), base_url="http://t") as c:
            assert value(await scrape(c), RESTARTS, model=GPU) == 0
    finally:
        await restarted.state.engine.dispose()


# ---- rule 7: 0 from the first scrape, before any crash ----


async def test_step6_rule7_restart_counter_at_zero_before_any_crash(
    client: AsyncClient, models_dir: Path
) -> None:
    await register_gpu_model(client, models_dir)
    await deploy(client, GPU, "1")
    assert value(await scrape(client), RESTARTS, model=GPU) == 0


# ---- rule 8: only model and state labels; versions added together; nothing secret ----


async def test_step6_rule8_versions_added_together(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await register_gpu_model(client, models_dir, version="1")
    await register_gpu_model(client, models_dir, version="2")
    await deploy(client, GPU, "1", gpu_share=0.45, max_model_len=512)
    await deploy(client, GPU, "2", gpu_share=0.45, max_model_len=512)
    await reconcile()
    await reconcile()
    assert states_of(await scrape(client), GPU) == only("ready", 2)


async def test_step6_rule8_only_model_and_state_labels(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    await ready_model(client, models_dir, reconcile, name=CPU)
    for sample in await scrape(client):
        if sample.name == DEPLOYMENTS:
            assert set(sample.labels) == {"model", "state"}, sample
        elif sample.name == RESTARTS:
            assert set(sample.labels) == {"model"}, sample
        elif sample.name == DURATION + "_bucket":
            assert set(sample.labels) == {"le"}, sample
        else:
            assert sample.labels == {}, sample


async def test_step6_rule8_no_ids_reasons_logs_paths_or_tokens(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    driver.log_text = "secret log line"
    await ready_model(client, models_dir, reconcile)
    deployment_id, _ = driver.by_name(driver.names()[0])
    driver.kill(driver.names()[0], exit_code=139)
    await reconcile()
    assert (await deployment(client, GPU, "1"))["reason"]
    body = (await client.get("/metrics", headers=METRICS_HEADERS)).text
    for forbidden in (
        deployment_id,
        "exited with code",
        "secret log line",
        HOST_MODELS_DIR,
        str(models_dir),
        ADMIN_TOKEN,
        SESSION_TOKEN,
        "tester",
        'version="',
        'team="',
    ):
        assert forbidden not in body, forbidden
    labels = {v for s in samples(body) for k, v in s.labels.items() if k != "le"}
    assert labels <= {GPU, *STATES}


# ---- rule 9: database unreadable -> 503 ----


async def test_step6_rule9_database_down_gives_503(make_app: Callable[..., FastAPI]) -> None:
    broken = make_app(database_url=UNREACHABLE_DB)
    try:
        async with AsyncClient(transport=ASGITransport(app=broken), base_url="http://t") as c:
            resp = await c.get("/metrics", headers=METRICS_HEADERS)
    finally:
        await broken.state.engine.dispose()
    assert resp.status_code == 503
    assert "controlplane_deployments" not in resp.text
    assert "wrong" not in resp.text  # the database password is never shown


# ---- rule 14: loop errors ----


async def test_step6_rule14_loop_errors_counted(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    await ready_model(client, models_dir, reconcile, name=CPU)
    assert value(await scrape(client), ERRORS) == 0
    driver.docker_down = True
    with pytest.raises(RuntimeError):
        await reconcile()
    # Each of the 2 deployments failed its step, then the whole pass failed (orphan check).
    assert value(await scrape(client), ERRORS) == 3


async def test_step6_rule14_a_failed_pass_counts_once(
    client: AsyncClient, driver: FakeDriver, reconcile
) -> None:
    driver.docker_down = True  # no deployments: only the pass itself fails
    with pytest.raises(RuntimeError):
        await reconcile()
    assert value(await scrape(client), ERRORS) == 1


async def test_step6_rule14_model_crashes_are_not_loop_errors(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)
    driver.kill(driver.names()[0])
    await reconcile()
    driver.next_start_error = "boom"
    await reconcile()
    assert value(await scrape(client), ERRORS) == 0


# ---- rule 15: every pass is timed, failed ones too; skipped ones are not ----


async def test_step6_rule15_each_pass_timed(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await ready_model(client, models_dir, reconcile)  # 2 passes
    driver.docker_down = True
    with pytest.raises(RuntimeError):
        await reconcile()  # a failed pass is still timed
    found = await scrape(client)
    assert value(found, DURATION + "_count") == 3
    assert value(found, DURATION + "_sum") > 0


async def test_step6_rule15_pass_skipped_for_the_lock_is_not_timed(
    client: AsyncClient, engine: AsyncEngine, app: FastAPI
) -> None:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": RECONCILER_LOCK_ID})
        try:
            assert await app.state.reconciler.tick() is False
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": RECONCILER_LOCK_ID})
    found = await scrape(client)
    assert value(found, DURATION + "_count") == 0
    assert value(found, ERRORS) == 0


# ---- rule 16: duration buckets ----


async def test_step6_rule16_duration_buckets(client: AsyncClient, reconcile) -> None:
    await reconcile()
    bounds = [s.labels["le"] for s in await scrape(client) if s.name == DURATION + "_bucket"]
    expected = ["0.01", "0.025", "0.05", "0.1", "0.25", "0.5", "1.0", "2.5", "5.0", "10.0"]
    assert bounds == expected + ["30.0", "+Inf"]


# ---- rule 17: both loop metrics at 0 from the start, and again after a restart ----


async def test_step6_rule17_loop_metrics_at_zero_before_any_pass(client: AsyncClient) -> None:
    found = await scrape(client)
    assert value(found, ERRORS) == 0
    assert value(found, DURATION + "_count") == 0


async def test_step6_rule17_loop_metrics_start_again_at_zero(
    client: AsyncClient, driver: FakeDriver, make_app: Callable[..., FastAPI], reconcile
) -> None:
    driver.docker_down = True
    with pytest.raises(RuntimeError):
        await reconcile()
    restarted = make_app()
    try:
        async with AsyncClient(transport=ASGITransport(app=restarted), base_url="http://t") as c:
            found = await scrape(c)
    finally:
        await restarted.state.engine.dispose()
    assert value(found, ERRORS) == 0
    assert value(found, DURATION + "_count") == 0
