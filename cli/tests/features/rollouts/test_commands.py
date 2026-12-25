"""Phase 4 step 4: `platform rollout`, `platform rollout status` and `platform rollback`. Each
test name starts with the number of the approved rollout rule it checks (`edge2` is the
approved edge case "rollback again changes nothing")."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from platform_cli.features.rollouts import commands as rollouts
from platform_cli.main import app
from support import runner

NAME = "qwen3-0.6b-gguf"
ROLLOUTS = "/admin/rollouts"
ROLLBACK = f"/admin/rollouts/{NAME}/rollback"


def _item(state: str = "pending", traffic: int = 0, **extra) -> dict:
    return {
        "model": NAME,
        "old_version": "1",
        "new_version": "2",
        "state": state,
        "traffic_percent": traffic,
        "canary_percent": 10,
        "then_percent": 50,
        "step_seconds": 600,
        "next_step_at": None,
        "reason": None,
        "started_at": datetime.now(UTC).isoformat(),
        "finished_at": None,
        "dataset": "general",
        "dataset_version": 1,
        "eval_run_id": None,
        "eval_score": None,
        "old_score": 55.0,
        "pass_mark": 45.0,
        "min_requests": 20,
        "speed_check": True,
        "canary_chats_needed": None,
        **extra,
    }


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(rollouts, "sleep", lambda seconds: None)


# ---- rule 1: start ----


def test_rollout_rule1_start_sends_the_plan_and_prints_it(cp):
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(201, json=_item())

    result = runner.invoke(app, ["rollout", f"{NAME}:2"])

    assert result.exit_code == 0, result.output
    assert result.stdout == (
        f"rollout of {NAME} from version 1 to version 2 started: "
        "10%, then 50%, then 100%, 10m per step\n"
    )
    sent = cp.seen[-1]
    assert json.loads(sent.content) == {
        "name": NAME,
        "version": "2",
        "canary": 10,
        "then": 50,
        "step_seconds": 600,
        "min_requests": 20,
        "speed_check": True,
    }


def test_rollout_rule1_options_are_sent(cp):
    item = _item(canary_percent=25, then_percent=75, step_seconds=30)
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(201, json=item)

    result = runner.invoke(
        app, ["rollout", f"{NAME}:2", "--canary", "25", "--then", "75", "--step-time", "30s"]
    )

    assert result.exit_code == 0, result.output
    assert result.stdout.endswith("25%, then 75%, then 100%, 30s per step\n")
    sent = json.loads(cp.seen[-1].content)
    assert (sent["canary"], sent["then"], sent["step_seconds"]) == (25, 75, 30)


# ---- rule 3: limits of the options ----


@pytest.mark.parametrize(
    "options",
    [
        ["--canary", "0"],
        ["--canary", "100"],
        ["--canary", "50", "--then", "50"],
        ["--then", "100"],
        ["--step-time", "9s"],
        ["--step-time", "25h"],
        ["--step-time", "soon"],
    ],
)
def test_rollout_rule3_options_out_of_range_are_usage_errors(cp, options):
    result = runner.invoke(app, ["rollout", f"{NAME}:2", *options])

    assert result.exit_code == 2
    assert cp.seen == []


# ---- rules 2, 4 and 5: refusals from the control plane are printed ----


def test_rollout_rules2_4_5_refusals_are_printed_with_exit_code_1(cp):
    detail = f"a rollout of {NAME} is already in progress (state: canary)"
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(409, json={"detail": detail})

    result = runner.invoke(app, ["rollout", f"{NAME}:2"])

    assert result.exit_code == 1
    assert detail in result.stderr


# ---- rules 10 and 11: rollback ----


def test_rollout_rule10_rollback_prints_the_version_it_goes_back_to(cp):
    cp.responses[("POST", ROLLBACK)] = httpx.Response(
        200, json={"outcome": "started", "rollout": _item("rolling_back")}
    )

    result = runner.invoke(app, ["rollback", NAME])

    assert result.exit_code == 0, result.output
    assert result.stdout == f"rolling back {NAME} to version 1\n"


def test_rollout_rule11_rollback_with_nothing_to_roll_back_exits_1(cp):
    detail = f"{NAME} has no rollout to roll back"
    cp.responses[("POST", ROLLBACK)] = httpx.Response(409, json={"detail": detail})

    result = runner.invoke(app, ["rollback", NAME])

    assert result.exit_code == 1
    assert detail in result.stderr


@pytest.mark.parametrize(
    ("outcome", "message"),
    [
        ("already_rolling_back", f"{NAME} is already rolling back"),
        ("already_rolled_back", f"{NAME}'s latest rollout is already rolled back"),
    ],
)
def test_rollout_edge2_rollback_again_exits_0_and_says_so(cp, outcome, message):
    cp.responses[("POST", ROLLBACK)] = httpx.Response(
        200, json={"outcome": outcome, "rollout": _item("rolled_back")}
    )

    result = runner.invoke(app, ["rollback", NAME])

    assert result.exit_code == 0
    assert result.stdout == message + "\n"


# ---- rule 12: status ----


def test_rollout_rule12_status_prints_a_table(cp):
    next_step = datetime.now(UTC) + timedelta(minutes=5, seconds=3)
    items = [
        _item("canary", 10, next_step_at=next_step.isoformat()),
        {**_item("rolled_back", 0, reason="rolled back by hand"), "model": "other"},
    ]
    cp.responses[("GET", ROLLOUTS)] = httpx.Response(200, json={"data": items})

    result = runner.invoke(app, ["rollout", "status"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == [
        "MODEL",
        "FROM",
        "TO",
        "STATE",
        "TRAFFIC",
        "SPEED",
        "NEXT",
        "STEP",
        "REASON",
    ]
    assert lines[1].split()[:7] == [NAME, "1", "2", "canary", "10%", "on", "5m"]
    assert lines[1].split()[-1] == "-"
    assert lines[2].split()[:7] == ["other", "1", "2", "rolled_back", "0%", "on", "-"]
    assert lines[2].endswith("rolled back by hand")


def test_rollout_rule12_status_of_one_name_asks_for_that_name(cp):
    cp.responses[("GET", ROLLOUTS)] = httpx.Response(200, json={"data": [_item()]})

    result = runner.invoke(app, ["rollout", "status", NAME])

    assert result.exit_code == 0, result.output
    assert cp.seen[-1].url.params["model"] == NAME


# ---- rule 16: --wait follows the rollout to its end ----


def _sequence(cp, *items: dict) -> None:
    cp.sequences[("GET", ROLLOUTS)] = [httpx.Response(200, json={"data": [i]}) for i in items]


def test_rollout_rule16_wait_prints_each_change_and_exits_0_when_complete(cp, no_sleep):
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(201, json=_item())
    _sequence(
        cp,
        _item("pending", 0),
        _item("canary", 10),
        _item("canary", 10),
        _item("canary", 50),
        _item("finishing", 100),
        _item("complete", 100, reason=f"reached 100%; {NAME}:1 drained and stopped"),
    )

    result = runner.invoke(app, ["rollout", f"{NAME}:2", "--wait"])

    assert result.exit_code == 0, result.output
    assert result.stderr.splitlines()[1:] == [
        "  pending",
        "  canary 10%",
        "  canary 50%",
        "  finishing 100%",
        "  complete",
    ]
    assert result.stdout == f"rollout of {NAME} to version 2 is complete\n"


def test_rollout_rule16_wait_exits_1_with_the_reason_when_rolled_back(cp, no_sleep):
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(201, json=_item())
    _sequence(cp, _item("canary", 10), _item("rolled_back", 0, reason="rolled back by hand"))

    result = runner.invoke(app, ["rollout", f"{NAME}:2", "--wait"])

    assert result.exit_code == 1
    assert f"error: rollout of {NAME} was rolled back: rolled back by hand" in result.stderr


# ---- step 5 rules 2, 12 and 14: the gate and check options are sent ----


def test_gate_rules2_12_14_dataset_min_requests_and_no_speed_check_are_sent(cp):
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(201, json=_item())

    result = runner.invoke(
        app,
        [
            "rollout",
            f"{NAME}:2",
            "--dataset",
            "general:1",
            "--min-requests",
            "5",
            "--no-speed-check",
        ],
    )

    assert result.exit_code == 0, result.output
    sent = json.loads(cp.seen[-1].content)
    assert (sent["dataset"], sent["min_requests"], sent["speed_check"]) == ("general:1", 5, False)


def test_gate_rule12_min_requests_below_1_is_a_usage_error(cp):
    result = runner.invoke(app, ["rollout", f"{NAME}:2", "--min-requests", "0"])

    assert result.exit_code == 2
    assert cp.seen == []


# ---- step 5 rule 14: the speed check setting is shown ----


def test_gate_rule14_status_shows_the_speed_check_setting(cp):
    item = _item("canary", 10, speed_check=False)
    cp.responses[("GET", ROLLOUTS)] = httpx.Response(200, json={"data": [item]})

    result = runner.invoke(app, ["rollout", "status"])

    assert result.stdout.splitlines()[1].split()[5] == "off"


# ---- step 5 rule 17: waiting for canary chats ----


def test_gate_rule17_status_shows_the_canary_chats_still_needed(cp):
    past = datetime.now(UTC) - timedelta(seconds=5)
    item = _item("canary", 10, next_step_at=past.isoformat(), canary_chats_needed=15)
    cp.responses[("GET", ROLLOUTS)] = httpx.Response(200, json={"data": [item]})

    result = runner.invoke(app, ["rollout", "status"])

    assert "waiting for 15 more canary chats" in result.stdout.splitlines()[1]


# ---- step 5 rule 19: --wait shows evaluating, and a failed gate exits 1 ----


def test_gate_rule19_wait_shows_evaluating_and_exits_1_on_failed_eval(cp, no_sleep):
    reason = (
        f"{NAME}:3 scored 12.5 on general v1, below the pass mark 45.0 "
        f"({NAME}:1 scored 55.0, margin 10)"
    )
    cp.responses[("POST", ROLLOUTS)] = httpx.Response(201, json=_item())
    _sequence(cp, _item("pending"), _item("evaluating"), _item("failed_eval", reason=reason))

    result = runner.invoke(app, ["rollout", f"{NAME}:3", "--wait"])

    assert result.exit_code == 1
    assert result.stderr.splitlines()[1:3] == ["  pending", "  evaluating"]
    assert f"error: rollout of {NAME} failed the eval gate: {reason}" in result.stderr
