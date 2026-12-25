"""Phase 4 step 5: the eval gate and automatic rollback, control plane side. Each test name
starts with the number of the approved step 5 rule it checks.

Golden dataset: 10 questions of 10 points each. Version 1's baseline is 100.0, so with the
default margin of 10 the pass mark is 90.0. The fake gateway reports the chats of each side
("stable" and "canary"); a step needs 20 canary chats by default."""

import asyncio
from pathlib import Path

from httpx import AsyncClient

from fakes.gateway_metrics import FakeGatewayMetrics
from fakes.runtime import FakeClock, FakeDriver
from rollout_helpers import (
    NAME,
    baseline,
    chats,
    eval_idle,
    rollout,
    setup,
    start,
    to_canary,
    to_evaluated,
    url_of,
    write_golden,
    wrong_answers,
)
from support import deploy, register_cpu_model, routes, state_of

STEP = 600


def _route(found: list[dict]) -> dict:
    return next(r for r in found if r["model"] == NAME)


async def _ready_new(client, reconcile, before_eval=None) -> None:
    """Start the rollout and bring version 2 to ready (the eval starts on that pass).
    `before_eval` runs once version 2's container exists, before its eval starts."""
    response = await start(client)
    assert response.status_code == 201, response.text
    await reconcile()
    if before_eval is not None:
        before_eval()
    await reconcile()


# ---- rule 1: evaluating, before any traffic ----


async def test_gate_rule1_a_ready_new_version_is_evaluated_before_any_traffic(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile, driver
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await _ready_new(client, reconcile)

    item = await rollout(client)
    split = _route(await routes(client))["split"]
    await eval_idle(app)

    assert (item["state"], item["traffic_percent"]) == ("evaluating", 0)
    assert split is None
    asked_urls = {url for url, _ in model_server.asked[-10:]}
    assert asked_urls == {url_of(driver, "2")}


# ---- rule 2: the dataset ----


async def test_gate_rule2_the_newest_general_dataset_is_the_default(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)

    item = (await start(client)).json()

    assert (item["dataset"], item["dataset_version"]) == ("general", 1)


async def test_gate_rule2_a_given_dataset_is_used(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    write_golden(evals_dir, version=2)
    # Version 1 has a score on general v1 only; asking for v1 explicitly works.

    item = (await start(client, dataset="general:1")).json()

    assert (item["dataset"], item["dataset_version"]) == ("general", 1)


# ---- rules 3 and 4: the pass mark is the old score minus the margin ----


async def test_gate_rule3_a_score_exactly_at_the_pass_mark_passes(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile, driver
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await _ready_new(client, reconcile, lambda: wrong_answers(model_server, driver, "2", 1))
    await eval_idle(app)  # version 2 scores 90.0
    await reconcile()

    item = await rollout(client)

    assert item["state"] == "canary"
    assert (item["old_score"], item["eval_score"], item["pass_mark"]) == (100.0, 90.0, 90.0)


async def test_gate_rule4_the_margin_is_a_setting(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    make_app,
    driver,
) -> None:
    from httpx import ASGITransport

    strict = make_app(eval_gate_margin=5)
    headers = dict(client.headers)
    async with AsyncClient(
        transport=ASGITransport(app=strict), base_url="http://test", headers=headers
    ) as c:
        tick = strict.state.reconciler.tick
        await setup(c, strict, models_dir, evals_dir, model_server, tick)
        await _ready_new(c, tick, lambda: wrong_answers(model_server, driver, "2", 1))
        await eval_idle(strict)  # 90.0 < 95.0
        await tick()
        item = await rollout(c)
    await strict.state.engine.dispose()

    assert (item["state"], item["pass_mark"]) == ("failed_eval", 95.0)


# ---- rule 5: no baseline, no rollout ----


async def test_gate_rule5_an_old_version_without_a_score_is_refused_with_409(
    client: AsyncClient, models_dir: Path, evals_dir: Path, reconcile
) -> None:
    write_golden(evals_dir)
    for version in ("1", "2"):
        await register_cpu_model(client, models_dir, version=version)
    await deploy(client, NAME, "1")
    await reconcile()
    await reconcile()

    response = await start(client)

    assert response.status_code == 409
    assert response.json() == {
        "detail": f"{NAME}:1 has no eval score on general v1; run platform eval run {NAME}:1 first"
    }
    assert (await client.get("/admin/rollouts")).json()["data"] == []
    assert (await client.get(f"/admin/deployments/{NAME}/2")).status_code == 404


# ---- rule 6: below the pass mark: failed_eval, no traffic ever ----


async def test_gate_rule6_a_score_below_the_pass_mark_ends_in_failed_eval(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    driver,
    clock: FakeClock,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await _ready_new(client, reconcile, lambda: wrong_answers(model_server, driver, "2", 8))
    await eval_idle(app)  # version 2 scores 20.0
    await reconcile()
    item = await rollout(client)
    split = _route(await routes(client))["split"]
    clock.advance(seconds=6)
    await reconcile()

    assert item["state"] == "failed_eval"
    assert item["reason"] == (
        f"{NAME}:2 scored 20.0 on general v1, below the pass mark 90.0 "
        f"({NAME}:1 scored 100.0, margin 10)"
    )
    assert item["traffic_percent"] == 0
    assert split is None
    assert await state_of(client, NAME, "2") == "stopped"
    assert await state_of(client, NAME, "1") == "ready"


# ---- rule 7: a passing score goes on to the canary ----


async def test_gate_rule7_a_passing_score_starts_the_canary_and_is_stored(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)

    item = await to_canary(client, app, reconcile)

    assert item["reason"] == "eval passed: 100.0 ≥ 90.0"
    assert item["eval_run_id"] is not None
    run = (await client.get(f"/admin/evals/runs/{item['eval_run_id']}")).json()
    assert run["score"] == 100.0
    assert _route(await routes(client))["split"] == {"2": 10, "1": 90}


# ---- rule 8: the eval itself fails; or a restart interrupts it ----


async def test_gate_rule8_an_eval_that_cannot_run_ends_in_failed_eval(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await start(client)
    # The dataset was used for the baseline, so it is frozen; changing it makes the eval fail.
    path = evals_dir / "general" / "v1.jsonl"
    path.write_text(path.read_text().replace('"yes"', '"YES!"'))
    await reconcile()
    await reconcile()

    item = await rollout(client)

    assert item["state"] == "failed_eval"
    assert item["reason"] == (
        f"the eval of {NAME}:2 failed: dataset general v1 has changed since it was first "
        "used; make a new version instead"
    )


async def test_gate_rule8_an_eval_interrupted_by_a_restart_is_started_again(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile, make_app
) -> None:
    from httpx import ASGITransport

    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    gate = asyncio.Event()

    async def hold(_count: int) -> None:
        await gate.wait()

    model_server.before_answer = hold
    await _ready_new(client, reconcile)
    first_run = (await rollout(client))["eval_run_id"]
    await app.state.evals.close()  # the control plane stops in the middle of the eval
    model_server.before_answer = None

    restarted = make_app()
    async with restarted.router.lifespan_context(restarted):
        async with AsyncClient(
            transport=ASGITransport(app=restarted),
            base_url="http://test",
            headers=dict(client.headers),
        ) as after:
            await restarted.state.reconciler.tick()
            again = await rollout(after)
            await eval_idle(restarted)
            await restarted.state.reconciler.tick()
            done = await rollout(after)

    assert again["state"] == "evaluating"
    assert again["eval_run_id"] != first_run
    assert done["state"] == "canary"


# ---- rule 10: the gateway is told which version is the canary ----


async def test_gate_rule10_routes_name_the_canary_version_only_during_the_canary(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    before = _route(await routes(client))["canary"]
    await _ready_new(client, reconcile)
    evaluating = _route(await routes(client))["canary"]
    await eval_idle(app)
    await reconcile()

    during = _route(await routes(client))["canary"]

    assert (before, evaluating, during) == (None, None, "2")


# ---- rules 11 and 12: counts since the step began; checked from min-requests on ----


async def test_gate_rule11_chats_before_the_step_began_do_not_count(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    # Errors from before this rollout's canary (an earlier rollout, say).
    gateway_metrics.add("canary", 20, errors=20)
    await to_canary(client, app, reconcile)
    chats(gateway_metrics, canary=20, stable=180)

    await reconcile()

    assert (await rollout(client))["state"] == "canary"


async def test_gate_rule11_the_step_start_counts_survive_a_restart(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
    make_app,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()  # the step's starting counts are stored
    gateway_metrics.add("canary", 20, errors=3)
    gateway_metrics.add("stable", 180)

    restarted = make_app()
    await restarted.state.reconciler.tick()
    await restarted.state.engine.dispose()

    # Counted from the stored start of the step, the canary has 3 errors in 20 chats.
    assert (await rollout(client))["state"] == "rolling_back"


async def test_gate_rule12_no_check_before_the_canary_has_min_requests_chats(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()
    gateway_metrics.add("canary", 19, errors=19)
    gateway_metrics.add("stable", 100)
    await reconcile()
    at_19 = await rollout(client)

    gateway_metrics.add("canary", 1, errors=1)
    await reconcile()

    assert at_19["state"] == "canary"
    assert (await rollout(client))["state"] == "rolling_back"


async def test_gate_rule12_min_requests_is_an_option(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    item = await to_canary(client, app, reconcile, min_requests=5)
    await reconcile()
    gateway_metrics.add("canary", 5, errors=5)
    gateway_metrics.add("stable", 100)

    await reconcile()

    assert item["min_requests"] == 5
    assert (await rollout(client))["state"] == "rolling_back"


# ---- rule 13: the error check ----


async def test_gate_rule13_canary_errors_above_stable_plus_5_points_roll_back(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()
    gateway_metrics.add("canary", 20, errors=3)
    gateway_metrics.add("stable", 180)

    await reconcile()

    item = await rollout(client)
    assert item["state"] == "rolling_back"
    assert item["reason"] == (
        "auto rollback: canary error rate 15.0% (3/20) vs stable 0.0% (0/180), limit +5 points"
    )


async def test_gate_rule13_errors_up_to_stable_plus_5_points_do_not_roll_back(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()
    gateway_metrics.add("canary", 20, errors=1)  # 5.0%: not above 0.0% + 5 points
    gateway_metrics.add("stable", 180)

    await reconcile()

    assert (await rollout(client))["state"] == "canary"


# ---- rule 14 (amended): the speed check ----
# Roll back only when the canary's p95 is above 1.5x the stable p95 AND at least 0.25 s slower.
# p95 is estimated inside its bucket, the way Prometheus's histogram_quantile does.


async def _speed_case(client, app, models_dir, evals_dir, model_server, reconcile, **options):
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    item = await to_canary(client, app, reconcile, **options)
    await reconcile()  # stores the step's start counts
    return item


async def test_gate_rule14_a_canary_much_slower_than_stable_rolls_back(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    item = await _speed_case(client, app, models_dir, evals_dir, model_server, reconcile)
    gateway_metrics.add("canary", 20, seconds=4.0)  # bucket 2.5-5 s: p95 4.88 s
    gateway_metrics.add("stable", 180, seconds=0.2)  # bucket 0.15-0.2 s: p95 0.20 s

    await reconcile()

    after = await rollout(client)
    assert item["speed_check"] is True
    assert after["state"] == "rolling_back"
    assert after["reason"] == (
        "auto rollback: canary p95 4.88 s vs stable p95 0.20 s, limit 1.5x and +0.25 s"
    )


async def test_gate_rule14_p95_is_estimated_inside_its_bucket(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await _speed_case(client, app, models_dir, evals_dir, model_server, reconcile)
    gateway_metrics.add("canary", 20, seconds=0.6)  # bucket 0.5-0.75 s, 95% of the way up

    gateway_metrics.add("stable", 180, seconds=0.2)

    await reconcile()

    after = await rollout(client)
    assert after["state"] == "rolling_back"
    assert after["reason"] == (
        "auto rollback: canary p95 0.74 s vs stable p95 0.20 s, limit 1.5x and +0.25 s"
    )


async def test_gate_rule14_a_canary_less_than_0_25_s_slower_does_not_roll_back(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await _speed_case(client, app, models_dir, evals_dir, model_server, reconcile)
    gateway_metrics.add("canary", 20, seconds=0.4)  # p95 0.40 s: 2x, but only 0.2 s slower
    gateway_metrics.add("stable", 180, seconds=0.2)  # p95 0.20 s

    await reconcile()

    after = await rollout(client)
    assert after["state"] == "canary"
    assert not (after["reason"] or "").startswith("auto rollback")


async def test_gate_rule14_one_slow_chat_among_few_canary_chats_does_not_roll_back(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    """The live demo case: 13 quick canary chats and one at 0.45 s, at --min-requests 5."""
    await _speed_case(client, app, models_dir, evals_dir, model_server, reconcile, min_requests=5)
    gateway_metrics.add("canary", 13, seconds=0.2)
    gateway_metrics.add("canary", 1, seconds=0.45)  # p95 0.43 s
    gateway_metrics.add("stable", 65, seconds=0.2)  # p95 0.20 s

    await reconcile()

    after = await rollout(client)
    assert after["state"] == "canary"
    assert not (after["reason"] or "").startswith("auto rollback")


async def test_gate_rule14_a_canary_much_slower_but_under_1_5x_does_not_roll_back(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await _speed_case(client, app, models_dir, evals_dir, model_server, reconcile)
    gateway_metrics.add("canary", 37, seconds=4.0)
    gateway_metrics.add("canary", 3, seconds=6.0)  # p95 6.67 s
    gateway_metrics.add("stable", 171, seconds=3.0)
    gateway_metrics.add("stable", 9, seconds=6.0)  # p95 5.00 s: 1.33x, 1.67 s slower

    await reconcile()

    after = await rollout(client)
    assert after["state"] == "canary"
    assert not (after["reason"] or "").startswith("auto rollback")


async def test_gate_rule14_no_speed_check_ignores_a_slow_canary(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    item = await to_canary(client, app, reconcile, speed_check=False)
    await reconcile()
    gateway_metrics.add("canary", 20, seconds=4.0)
    gateway_metrics.add("stable", 180, seconds=0.2)

    await reconcile()

    assert item["speed_check"] is False
    assert (await rollout(client))["state"] == "canary"


# ---- rule 15: a dead canary ----


async def test_gate_rule15_a_restarting_canary_rolls_back_at_once(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    driver: FakeDriver,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    driver.kill(f"offserve-model-{NAME}-2")

    await reconcile()

    item = await rollout(client)
    assert item["state"] in ("rolling_back", "rolled_back")
    assert item["reason"] == f"auto rollback: {NAME}:2 is restarting during the canary"


# ---- rule 16: an automatic rollback works like a hand rollback ----


async def test_gate_rule16_auto_rollback_moves_everything_back_and_drains_the_canary(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
    clock: FakeClock,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()
    gateway_metrics.add("canary", 20, errors=10)
    gateway_metrics.add("stable", 180)
    await reconcile()
    split = _route(await routes(client))["split"]
    new_state = await state_of(client, NAME, "2")

    clock.advance(seconds=6)
    await reconcile()

    assert split == {"2": 0, "1": 100}
    assert new_state == "draining"
    done = await rollout(client)
    assert done["state"] == "rolled_back"
    assert done["reason"].startswith("auto rollback: canary error rate 50.0% (10/20)")
    assert await state_of(client, NAME, "2") == "stopped"
    assert await state_of(client, NAME, "1") == "ready"
    assert _route(await routes(client))["split"] is None


# ---- rule 17: a step needs the step time and enough canary chats ----


async def test_gate_rule17_a_step_waits_for_enough_canary_chats(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
    clock: FakeClock,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()
    chats(gateway_metrics, canary=5, stable=45)
    clock.advance(seconds=STEP)
    await reconcile()
    waiting = await rollout(client)

    chats(gateway_metrics, canary=15, stable=135)
    await reconcile()

    assert (waiting["state"], waiting["traffic_percent"]) == ("canary", 10)
    assert waiting["canary_chats_needed"] == 15
    stepped = await rollout(client)
    assert stepped["traffic_percent"] == 50
    assert stepped["canary_chats_needed"] == 20  # a new step counts from 0 again


# ---- rule 18: no numbers, or a gateway restart ----


async def test_gate_rule18_without_gateway_numbers_nothing_moves(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
    clock: FakeClock,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    await reconcile()
    chats(gateway_metrics, canary=20, stable=180)
    gateway_metrics.add("canary", 20, errors=20)
    gateway_metrics.down = True
    clock.advance(seconds=STEP)

    await reconcile()

    item = await rollout(client)
    assert (item["state"], item["traffic_percent"]) == ("canary", 10)


async def test_gate_rule18_the_dead_canary_check_works_without_gateway_numbers(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
    driver: FakeDriver,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await to_canary(client, app, reconcile)
    gateway_metrics.down = True
    driver.kill(f"offserve-model-{NAME}-2")

    await reconcile()

    assert (await rollout(client))["reason"] == (
        f"auto rollback: {NAME}:2 is restarting during the canary"
    )


async def test_gate_rule18_a_gateway_restart_resets_the_step_start_counts(
    client: AsyncClient,
    app,
    models_dir: Path,
    evals_dir: Path,
    model_server,
    reconcile,
    gateway_metrics: FakeGatewayMetrics,
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    chats(gateway_metrics, canary=100, stable=900)
    await to_canary(client, app, reconcile)
    await reconcile()  # the step's starting counts: 100 and 900
    gateway_metrics.restart()
    chats(gateway_metrics, canary=5, stable=45)
    await reconcile()  # counts went down: start again from 5 and 45
    chats(gateway_metrics, canary=20, stable=180)

    await reconcile()

    item = await rollout(client)
    assert item["state"] == "canary"
    assert item["canary_chats_needed"] == 0


# ---- hand rollback during evaluating (rule 6 states; step 4 rule 10) ----


async def test_gate_rollback_by_hand_during_evaluating_stops_the_new_version(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await _ready_new(client, reconcile)

    response = await client.post(f"/admin/rollouts/{NAME}/rollback")
    await eval_idle(app)
    await reconcile()
    await reconcile()

    assert response.status_code == 200
    item = await rollout(client)
    assert item["state"] in ("rolling_back", "rolled_back")
    assert item["reason"] == "rolled back by hand"


async def test_gate_rule3_the_latest_finished_score_of_the_old_version_is_used(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile)
    await baseline(client, app)  # a second baseline run; the newest finished one counts

    item = await to_evaluated(client, app, reconcile)

    assert item["old_score"] == 100.0
