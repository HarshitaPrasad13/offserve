"""Phase 4 step 4: canary rollouts and rollback, control plane side. Each test name starts with
the number of the approved rollout rule it checks; `edge1` to `edge3` are the three approved
edge cases of rollback (during finishing; already rolling back or rolled back; a failed
rollback after completion), and `after_completion` is the approved answer to question 1.

Steps happen on the deployment loop's pass (`reconcile`), with a fake clock, so the tests
never wait for real time.

Since step 5, a rollout passes the eval gate before its canary, and a step needs enough canary
chats: here version 1 has a baseline score, every version passes the gate, and the fake gateway
reports enough healthy chats on every pass (`world`)."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import rollout_helpers
from fakes.runtime import FakeClock, FakeDriver
from support import deploy, register_cpu_model, routes, state_of, undeploy

NAME = "qwen3-0.6b-gguf"
ADMIN_TOKEN = "test-admin-token-" + "x" * 32  # as in conftest.py
STEP = 600  # the default step time: 10 minutes
# The deployment's own reason after 3 failed starts with the fake Docker's error "boom".
FAILED_START = "failed 3 times in 10 minutes; last: could not start the container: boom"


class _World:
    app: FastAPI
    evals_dir: Path
    model_server: object


W = _World()


@pytest.fixture(autouse=True)
def world(app, evals_dir, model_server, gateway_metrics):
    W.app, W.evals_dir, W.model_server = app, evals_dir, model_server
    gateway_metrics.auto_chats = True
    rollout_helpers.write_golden(evals_dir)
    model_server.default = "yes"


async def _start(client: AsyncClient, version: str = "2", **options):
    return await client.post("/admin/rollouts", json={"name": NAME, "version": version, **options})


async def _rollback(client: AsyncClient, name: str = NAME):
    return await client.post(f"/admin/rollouts/{name}/rollback")


async def _rollout(client: AsyncClient, name: str = NAME) -> dict:
    response = await client.get("/admin/rollouts", params={"model": name})
    assert response.status_code == 200, response.text
    [item] = response.json()["data"]
    return item


def _split(found: list[dict]) -> dict | None:
    return next(r for r in found if r["model"] == NAME)["split"]


async def _registered(client: AsyncClient, models_dir: Path, *versions: str) -> None:
    for version in versions:
        await register_cpu_model(client, models_dir, version=version)


async def _ready(client: AsyncClient, reconcile, *versions: str) -> None:
    for version in versions:
        assert (await deploy(client, NAME, version)).status_code == 201
    await reconcile()
    await reconcile()
    for version in versions:
        assert await state_of(client, NAME, version) == "ready"


async def _setup(client: AsyncClient, models_dir: Path, reconcile) -> None:
    """Versions 1 and 2 registered; version 1 ready and serving."""
    await _registered(client, models_dir, "1", "2")
    await _ready(client, reconcile, "1")
    await rollout_helpers.baseline(client, W.app)


async def _to_canary(client: AsyncClient, reconcile, **options) -> None:
    await rollout_helpers.to_canary(client, W.app, reconcile, **options)


async def _to_complete(client: AsyncClient, reconcile, clock: FakeClock) -> None:
    await _to_canary(client, reconcile)
    clock.advance(seconds=STEP)
    await reconcile()  # 50 %
    clock.advance(seconds=STEP)
    await reconcile()  # 100 %: version 1 draining
    clock.advance(seconds=6)
    await reconcile()  # version 1 stopped: complete
    assert (await _rollout(client))["state"] == "complete"


@asynccontextmanager
async def _restarted(make_app: Callable[..., FastAPI], **settings) -> AsyncIterator:
    """A new control plane on the same database: a client and its loop pass."""
    app = make_app(**settings)
    headers = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers
    ) as client:
        yield client, app.state.reconciler.tick
    await app.state.engine.dispose()


# ---- rule 1: start a rollout ----


async def test_rollout_rule1_start_answers_the_plan_with_defaults(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    response = await _start(client)

    assert response.status_code == 201, response.text
    item = response.json()
    assert {k: item[k] for k in ("model", "old_version", "new_version", "state")} == {
        "model": NAME,
        "old_version": "1",
        "new_version": "2",
        "state": "pending",
    }
    assert (item["canary_percent"], item["then_percent"], item["step_seconds"]) == (10, 50, 600)
    assert item["traffic_percent"] == 0


async def test_rollout_rule1_options_are_stored(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    item = (await _start(client, canary=25, then=75, step_seconds=30)).json()

    assert (item["canary_percent"], item["then_percent"], item["step_seconds"]) == (25, 75, 30)


# ---- rule 2: the old version is the one other ready version ----


async def test_rollout_rule2_no_ready_version_to_roll_out_from_is_409(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _registered(client, models_dir, "1", "2")

    response = await _start(client)

    assert response.status_code == 409
    assert response.json() == {
        "detail": f"{NAME} has no ready version to roll out from; deploy one first"
    }


async def test_rollout_rule2_more_than_one_ready_version_is_409(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _registered(client, models_dir, "1", "2", "3")
    await _ready(client, reconcile, "1", "3")

    response = await _start(client)

    assert response.status_code == 409
    assert response.json() == {
        "detail": f"{NAME} has more than one ready version (1, 3); undeploy all but one first"
    }
    assert (await client.get(f"/admin/deployments/{NAME}/2")).status_code == 404


# ---- rule 3: limits of the options ----


async def test_rollout_rule3_options_out_of_range_are_422(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    codes = [
        (await _start(client, **options)).status_code
        for options in (
            {"canary": 0},
            {"canary": 100},
            {"canary": 50, "then": 50},
            {"canary": 50, "then": 40},
            {"then": 100},
            {"step_seconds": 9},
            {"step_seconds": 86_401},
            {"canary": 10.5},
        )
    ]

    assert codes == [422] * 8
    assert (await client.get("/admin/rollouts")).json()["data"] == []


# ---- rule 4: one rollout per model name at a time ----


async def test_rollout_rule4_a_second_rollout_while_one_runs_is_409(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)
    await _start(client)

    response = await _start(client)

    assert response.status_code == 409
    assert response.json() == {
        "detail": f"a rollout of {NAME} is already in progress (state: pending)"
    }


# ---- rule 5: the new version: registered, not the old one, deployed with the fit check ----


async def test_rollout_rule5_an_unregistered_new_version_is_404(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    response = await _start(client, version="9")

    assert response.status_code == 404
    assert response.json() == {"detail": f"{NAME}:9 is not registered"}


async def test_rollout_rule5_the_version_already_serving_is_422(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    response = await _start(client, version="1")

    assert response.status_code == 422
    assert response.json() == {"detail": f"{NAME}:1 is already the version serving {NAME}"}


async def test_rollout_rule5_a_new_version_not_deployed_is_deployed(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    await _start(client)

    assert await state_of(client, NAME, "2") == "pending"


async def test_rollout_rule5_a_new_version_that_does_not_fit_is_refused_and_not_stored(
    client: AsyncClient, models_dir: Path, reconcile, make_app
) -> None:
    await _setup(client, models_dir, reconcile)

    async with _restarted(make_app, cpu_memory_gb=1.0) as (small, _):
        response = await _start(small)
        listed = (await small.get("/admin/rollouts")).json()["data"]

    assert response.status_code == 422
    assert "does not fit" in response.json()["detail"] or "needs" in response.json()["detail"]
    assert listed == []


# ---- rules 6 and 7: pending, then the canary, then each step after the step time ----


async def test_rollout_rule6_7_canary_steps_follow_the_step_time(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _start(client)
    await reconcile()
    loading = await _rollout(client)
    split_while_loading = _split(await routes(client))
    await reconcile()
    await rollout_helpers.eval_idle(W.app)
    await reconcile()
    canary = await _rollout(client)
    split_canary = _split(await routes(client))

    clock.advance(seconds=STEP - 1)
    await reconcile()
    still = await _rollout(client)
    clock.advance(seconds=1)
    await reconcile()
    half = await _rollout(client)
    split_half = _split(await routes(client))

    assert (loading["state"], loading["traffic_percent"]) == ("pending", 0)
    assert split_while_loading is None
    assert (canary["state"], canary["traffic_percent"]) == ("canary", 10)
    assert split_canary == {"2": 10, "1": 90}
    assert (still["state"], still["traffic_percent"]) == ("canary", 10)
    assert (half["state"], half["traffic_percent"]) == ("canary", 50)
    assert split_half == {"2": 50, "1": 50}


# ---- rule 8: at 100 %, the old version drains; then complete ----


async def test_rollout_rule8_at_100_the_old_version_drains_then_the_rollout_is_complete(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)
    clock.advance(seconds=STEP)
    await reconcile()
    clock.advance(seconds=STEP)
    await reconcile()
    finishing = await _rollout(client)
    old_state = await state_of(client, NAME, "1")
    split_finishing = _split(await routes(client))

    clock.advance(seconds=6)
    await reconcile()

    done = await _rollout(client)
    assert (finishing["state"], finishing["traffic_percent"]) == ("finishing", 100)
    assert old_state == "draining"
    assert split_finishing == {"2": 100, "1": 0}
    assert (done["state"], done["traffic_percent"]) == ("complete", 100)
    assert done["reason"] == f"reached 100%; {NAME}:1 drained and stopped"
    assert done["finished_at"] is not None
    assert await state_of(client, NAME, "1") == "stopped"
    assert _split(await routes(client)) is None
    assert (await client.get(f"/admin/traffic/{NAME}")).json()["split"] is None


# ---- rule 9: the new version fails to start: roll back ----


async def test_rollout_rule9_a_new_version_that_fails_to_start_is_rolled_back(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock, driver: FakeDriver
) -> None:
    await _setup(client, models_dir, reconcile)
    await _start(client)
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)
    await reconcile()

    item = await _rollout(client)
    assert item["state"] == "rolled_back"
    assert item["reason"] == f"{NAME}:2 failed to start: {FAILED_START}"
    assert await state_of(client, NAME, "1") == "ready"
    assert _split(await routes(client)) is None


# ---- rule 10: rollback by hand during the rollout ----


async def test_rollout_rule10_rollback_during_the_canary_drains_the_new_version(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)

    response = await _rollback(client)
    rolling = await _rollout(client)
    split_rolling = _split(await routes(client))
    new_state = await state_of(client, NAME, "2")
    clock.advance(seconds=6)
    await reconcile()

    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "started"
    assert (rolling["state"], rolling["traffic_percent"]) == ("rolling_back", 0)
    assert split_rolling == {"2": 0, "1": 100}
    assert new_state == "draining"
    done = await _rollout(client)
    assert (done["state"], done["reason"]) == ("rolled_back", "rolled back by hand")
    assert await state_of(client, NAME, "2") == "stopped"
    assert await state_of(client, NAME, "1") == "ready"
    assert _split(await routes(client)) is None


async def test_rollout_rule10_rollback_while_pending_stops_the_new_version(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)
    await _start(client)
    await reconcile()  # version 2 loading

    response = await _rollback(client)
    await reconcile()

    assert response.status_code == 200
    done = await _rollout(client)
    assert (done["state"], done["reason"]) == ("rolled_back", "rolled back by hand")
    assert await state_of(client, NAME, "2") == "stopped"


# ---- rule 11: nothing to roll back ----


async def test_rollout_rule11_rollback_with_no_rollout_at_all_is_409(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)

    response = await _rollback(client)

    assert response.status_code == 409
    assert response.json() == {"detail": f"{NAME} has no rollout to roll back"}


# ---- edge case 1: rollback while finishing ----


async def test_rollout_edge1_rollback_while_finishing_is_409(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)
    clock.advance(seconds=STEP)
    await reconcile()
    clock.advance(seconds=STEP)
    await reconcile()

    response = await _rollback(client)

    assert response.status_code == 409
    assert response.json() == {
        "detail": f"the rollout of {NAME} is finishing; roll back when it is complete"
    }
    assert (await _rollout(client))["state"] == "finishing"


# ---- edge case 2: already rolling back, or rolled back ----


async def test_rollout_edge2_rollback_again_changes_nothing(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)
    await _rollback(client)

    while_rolling = await _rollback(client)
    clock.advance(seconds=6)
    await reconcile()
    after = await _rollback(client)

    assert (while_rolling.status_code, while_rolling.json()["outcome"]) == (
        200,
        "already_rolling_back",
    )
    assert (after.status_code, after.json()["outcome"]) == (200, "already_rolled_back")
    assert (await _rollout(client))["reason"] == "rolled back by hand"


# ---- question 1: rollback after completion brings the previous version back ----


async def test_rollout_after_completion_rollback_brings_the_previous_version_back(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_complete(client, reconcile, clock)

    response = await _rollback(client)
    waiting = await _rollout(client)
    old_starting = await state_of(client, NAME, "1")
    await reconcile()  # version 1 loading
    await reconcile()  # version 1 ready: all traffic to it, version 2 draining
    switched = await _rollout(client)
    split_switched = _split(await routes(client))
    new_draining = await state_of(client, NAME, "2")
    clock.advance(seconds=6)
    await reconcile()

    assert response.status_code == 200, response.text
    assert response.json()["outcome"] == "started"
    assert (waiting["state"], waiting["traffic_percent"]) == ("rolling_back", 100)
    assert old_starting == "pending"
    assert (switched["state"], switched["traffic_percent"]) == ("rolling_back", 0)
    assert split_switched == {"2": 0, "1": 100}
    assert new_draining == "draining"
    done = await _rollout(client)
    assert (done["state"], done["reason"]) == (
        "rolled_back",
        "rolled back by hand after completion",
    )
    assert await state_of(client, NAME, "1") == "ready"
    assert await state_of(client, NAME, "2") == "stopped"
    assert _split(await routes(client)) is None


async def test_rollout_after_completion_a_deleted_previous_version_is_404(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_complete(client, reconcile, clock)
    assert (await client.delete(f"/admin/models/{NAME}/versions/1")).status_code == 200

    response = await _rollback(client)

    assert response.status_code == 404
    assert response.json() == {"detail": f"{NAME}:1 is not registered"}
    assert (await _rollout(client))["state"] == "complete"


async def test_rollout_after_completion_a_previous_version_that_does_not_fit_is_422(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock, make_app
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_complete(client, reconcile, clock)

    async with _restarted(make_app, cpu_memory_gb=1.0) as (small, _):
        response = await _rollback(small)
        item = await _rollout(small)

    assert response.status_code == 422
    assert item["state"] == "complete"
    assert await state_of(client, NAME, "1") == "stopped"


# ---- edge case 3: the previous version fails to start during a rollback after completion ----


async def test_rollout_edge3_a_failed_rollback_after_completion_keeps_the_new_version(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock, driver: FakeDriver
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_complete(client, reconcile, clock)
    await _rollback(client)
    driver.next_start_error = "boom"
    for _ in range(3):
        await reconcile()
        clock.advance(seconds=61)
    await reconcile()

    item = await _rollout(client)
    assert (item["state"], item["traffic_percent"]) == ("complete", 100)
    assert item["reason"] == (f"rollback failed: {NAME}:1 failed to start: {FAILED_START}")
    assert await state_of(client, NAME, "1") == "stopped"
    assert await state_of(client, NAME, "2") == "ready"
    assert _split(await routes(client)) is None


# ---- rule 12: status ----


async def test_rollout_rule12_status_lists_the_latest_rollout_per_name_with_the_next_step(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)

    items = (await client.get("/admin/rollouts")).json()["data"]

    [item] = items
    assert item["model"] == NAME
    assert item["state"] == "canary"
    assert item["next_step_at"] is not None
    assert item["reason"] == "eval passed: 100.0 ≥ 90.0"  # step 5 rule 7


async def test_rollout_rule12_status_shows_only_the_latest_rollout_of_a_name(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)
    await _rollback(client)
    clock.advance(seconds=6)
    await reconcile()
    await _to_canary(client, reconcile)

    items = (await client.get("/admin/rollouts")).json()["data"]

    assert [(i["model"], i["state"]) for i in items] == [(NAME, "canary")]


# ---- rule 13: one owner for the split while a rollout runs ----


async def test_rollout_rule13_traffic_and_undeploy_are_refused_during_a_rollout(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)
    message = {"detail": f"a rollout of {NAME} is in progress; use platform rollback {NAME}"}

    answers = [
        await client.put(
            f"/admin/traffic/{NAME}", json={"version": "2", "percent": 30, "rest": "1"}
        ),
        await client.delete(f"/admin/traffic/{NAME}"),
        await undeploy(client, NAME, "1"),
        await undeploy(client, NAME, "2"),
    ]

    assert [(a.status_code, a.json()) for a in answers] == [(409, message)] * 4
    assert _split(await routes(client)) == {"2": 10, "1": 90}


async def test_rollout_rule13_after_the_rollout_traffic_and_undeploy_work_again(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_complete(client, reconcile, clock)

    response = await undeploy(client, NAME, "2")

    assert response.status_code == 200


# ---- rule 14: a restart continues the rollout ----


async def test_rollout_rule14_a_control_plane_restart_continues_the_rollout(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock, make_app
) -> None:
    await _setup(client, models_dir, reconcile)
    await _to_canary(client, reconcile)
    clock.advance(seconds=STEP - 10)

    async with _restarted(make_app) as (after, after_pass):
        await after_pass()
        before_step = await _rollout(after)
        clock.advance(seconds=10)
        await after_pass()
        stepped = await _rollout(after)

    assert (before_step["state"], before_step["traffic_percent"]) == ("canary", 10)
    assert (stepped["state"], stepped["traffic_percent"]) == ("canary", 50)


# ---- rule 17: admin token; no new metrics ----


async def test_rollout_rule17_rollout_endpoints_need_the_admin_token(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _setup(client, models_dir, reconcile)
    no_token = {"Authorization": ""}

    codes = [
        (
            await client.post(
                "/admin/rollouts", json={"name": NAME, "version": "2"}, headers=no_token
            )
        ).status_code,
        (await client.get("/admin/rollouts", headers=no_token)).status_code,
        (await client.post(f"/admin/rollouts/{NAME}/rollback", headers=no_token)).status_code,
    ]

    assert codes == [401, 401, 401]
    assert (await client.get("/admin/rollouts")).json()["data"] == []


async def test_rollout_rule17_no_new_metrics(
    client: AsyncClient, models_dir: Path, reconcile, clock: FakeClock
) -> None:
    await _setup(client, models_dir, reconcile)
    before = (await client.get("/metrics")).text
    await _to_canary(client, reconcile)

    after = (await client.get("/metrics")).text

    def names(text: str) -> set[str]:
        return {line.split("{")[0].split(" ")[0] for line in text.splitlines() if line[:1] != "#"}

    assert names(after) == names(before)
    assert "rollout" not in after
