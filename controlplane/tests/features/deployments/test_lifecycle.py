"""States, health checks, crashes and restarts: rules 36 to 42 (sections F and G).

`reconcile()` runs one pass of the background loop; `clock.advance()` moves time forward.
"""

from datetime import datetime
from pathlib import Path

from httpx import AsyncClient

from fakes.runtime import FakeClock, FakeDriver, FakeProbe
from support import deploy, deployment, register_gpu_model, state_of

NAME = "offserve-model-qwen3-0.6b-1"


async def _deployed(client: AsyncClient, models_dir: Path) -> None:
    await register_gpu_model(client, models_dir)
    response = await deploy(client, "qwen3-0.6b", "1")
    assert response.status_code == 201, response.text


async def _ready(client: AsyncClient, models_dir: Path, reconcile) -> None:
    await _deployed(client, models_dir)
    await reconcile()  # pending -> loading (container started)
    await reconcile()  # loading -> ready (health check passed)
    assert await state_of(client, "qwen3-0.6b", "1") == "ready"


async def test_rule_36_a_deployment_goes_pending_loading_ready(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, probe: FakeProbe, reconcile
) -> None:
    await _deployed(client, models_dir)
    probe.healthy_all = False
    seen = [await state_of(client, "qwen3-0.6b", "1")]

    await reconcile()
    seen.append(await state_of(client, "qwen3-0.6b", "1"))
    await reconcile()
    seen.append(await state_of(client, "qwen3-0.6b", "1"))
    probe.healthy_all = True
    await reconcile()
    seen.append(await state_of(client, "qwen3-0.6b", "1"))

    assert seen == ["pending", "loading", "loading", "ready"]
    assert driver.names() == [NAME]


async def test_rule_37_ready_only_after_the_health_url_answers(
    client: AsyncClient, models_dir: Path, probe: FakeProbe, reconcile
) -> None:
    await _deployed(client, models_dir)
    probe.healthy_all = False
    await reconcile()
    for _ in range(3):
        await reconcile()
        assert await state_of(client, "qwen3-0.6b", "1") == "loading"
    probe.healthy_all = True
    await reconcile()

    assert await state_of(client, "qwen3-0.6b", "1") == "ready"
    assert probe.asked[-1].endswith(":8000/health")


async def test_rule_38_still_loading_after_10_minutes_counts_as_a_failed_start(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    probe: FakeProbe,
    clock: FakeClock,
    reconcile,
) -> None:
    await _deployed(client, models_dir)
    probe.healthy_all = False
    await reconcile()
    clock.advance(minutes=9, seconds=59)
    await reconcile()
    assert await state_of(client, "qwen3-0.6b", "1") == "loading"

    clock.advance(seconds=2)
    await reconcile()

    item = await deployment(client, "qwen3-0.6b", "1")
    assert item["state"] == "restarting"
    assert item["reason"] == "the model did not become ready within 10 minutes"
    assert item["restarts"] == 1
    assert driver.names() == []


async def test_rule_39_failed_never_becomes_ready_by_itself(
    client: AsyncClient,
    models_dir: Path,
    driver: FakeDriver,
    clock: FakeClock,
    reconcile,
) -> None:
    await _deployed(client, models_dir)
    driver.next_start_error = "image vllm is not on this machine"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)
    assert await state_of(client, "qwen3-0.6b", "1") == "failed"

    driver.next_start_error = None
    for _ in range(5):
        clock.advance(minutes=15)
        await reconcile()

    assert await state_of(client, "qwen3-0.6b", "1") == "failed"
    assert driver.names() == []


async def test_rule_40_crashed_container_is_noticed_and_restarted_after_10s(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)

    driver.kill(NAME, exit_code=137)
    await reconcile()
    after_crash = await deployment(client, "qwen3-0.6b", "1")
    clock.advance(seconds=9)
    await reconcile()
    before_wait = await state_of(client, "qwen3-0.6b", "1")
    clock.advance(seconds=1)
    await reconcile()
    after_wait = await state_of(client, "qwen3-0.6b", "1")
    await reconcile()

    assert after_crash["state"] == "restarting"
    assert after_crash["reason"] == "the container exited with code 137"
    assert after_crash["restarts"] == 1
    assert before_wait == "restarting"
    assert after_wait == "loading"
    assert await state_of(client, "qwen3-0.6b", "1") == "ready"
    assert driver.names() == [NAME]


async def test_rule_40_waits_grow_10_then_30_then_60_seconds(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)
    waits = []
    # Crashes 6 minutes apart: never 3 within 10 minutes, so it keeps restarting.
    for _ in range(4):
        driver.kill(NAME)
        await reconcile()
        item = await deployment(client, "qwen3-0.6b", "1")
        crashed_at, retry_at = item["state_changed_at"], item["next_attempt_at"]
        waits.append(_seconds_between(crashed_at, retry_at))
        clock.advance(minutes=1, seconds=1)
        await reconcile()
        await reconcile()
        assert await state_of(client, "qwen3-0.6b", "1") == "ready"
        clock.advance(minutes=5)

    assert waits == [10, 30, 60, 60]


async def test_rule_41_three_failures_in_10_minutes_mean_failed_with_saved_logs(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    driver.log_text = "\n".join(f"line {i}" for i in range(1, 201))
    await _ready(client, models_dir, reconcile)

    for _ in range(3):
        driver.kill(NAME, exit_code=1)
        await reconcile()
        clock.advance(seconds=61)
        await reconcile()  # restarted: loading
        await reconcile()  # ready

    item = await deployment(client, "qwen3-0.6b", "1")
    assert item["state"] == "failed"
    assert item["reason"] == "failed 3 times in 10 minutes; last: the container exited with code 1"
    assert item["saved_logs"].splitlines() == [f"line {i}" for i in range(151, 201)]
    assert driver.names() == []


async def test_rule_42_ten_quiet_minutes_reset_the_crash_count(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, clock: FakeClock, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)
    for _ in range(2):
        driver.kill(NAME)
        await reconcile()
        clock.advance(seconds=61)
        await reconcile()
        await reconcile()
    clock.advance(minutes=10)
    await reconcile()

    driver.kill(NAME)
    await reconcile()

    item = await deployment(client, "qwen3-0.6b", "1")
    assert item["state"] == "restarting"
    assert _seconds_between(item["state_changed_at"], item["next_attempt_at"]) == 10
    assert item["restarts"] == 3


async def test_rule_59_container_removed_from_outside_starts_again_without_counting(
    client: AsyncClient, models_dir: Path, driver: FakeDriver, reconcile
) -> None:
    await _ready(client, models_dir, reconcile)

    driver.remove_by_hand(NAME)
    await reconcile()
    moved_to = await state_of(client, "qwen3-0.6b", "1")
    await reconcile()
    await reconcile()

    item = await deployment(client, "qwen3-0.6b", "1")
    assert moved_to == "pending"
    assert (item["state"], item["restarts"]) == ("ready", 0)
    assert driver.names() == [NAME]


def _seconds_between(start: str, end: str) -> int:
    return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
