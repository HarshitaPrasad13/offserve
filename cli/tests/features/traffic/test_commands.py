"""Phase 4 step 3: `platform traffic` and the TRAFFIC column of `platform status`. Each test
name starts with the number of the approved split rule it checks."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from platform_cli.main import app
from support import runner

NAME = "qwen3-0.6b-gguf"
TRAFFIC = f"/admin/traffic/{NAME}"


def _split(*rows: tuple[str, int, str]) -> dict:
    return {
        "model": NAME,
        "split": [{"version": v, "percent": p, "state": s} for v, p, s in rows],
    }


# ---- rule 1: set ----


def test_split_rule1_set_sends_the_split_and_prints_both_shares(cp):
    cp.responses[("PUT", TRAFFIC)] = httpx.Response(
        200, json=_split(("2", 10, "ready"), ("1", 90, "ready"))
    )

    result = runner.invoke(app, ["traffic", "set", f"{NAME}:2", "10", "--rest", "1"])

    assert result.exit_code == 0, result.output
    assert result.stdout == f"{NAME}: 10% to version 2, 90% to version 1\n"
    sent = cp.seen[-1]
    assert (sent.method, sent.url.path) == ("PUT", TRAFFIC)
    assert json.loads(sent.content) == {"version": "2", "percent": 10, "rest": "1"}


def test_split_rule1_set_needs_rest(cp):
    result = runner.invoke(app, ["traffic", "set", f"{NAME}:2", "10"])

    assert result.exit_code == 2
    assert cp.seen == []


# ---- rule 2: whole percents from 0 to 100 ----


@pytest.mark.parametrize("percent", ["-1", "101", "10.5", "ten"])
def test_split_rule2_a_bad_percent_is_a_usage_error(cp, percent):
    result = runner.invoke(app, ["traffic", "set", f"{NAME}:2", percent, "--rest", "1"])

    assert result.exit_code == 2
    assert cp.seen == []


# ---- rules 3 to 5: the control plane's refusals are printed as they come ----


@pytest.mark.parametrize(
    ("status", "detail"),
    [
        (422, "the two versions must be different"),
        (404, f"{NAME}:9 is not registered"),
        (409, f"{NAME}:2 is not ready (state: loading); deploy it and wait until it is ready"),
    ],
)
def test_split_rules3_to_5_refusals_are_printed_with_exit_code_1(cp, status, detail):
    cp.responses[("PUT", TRAFFIC)] = httpx.Response(status, json={"detail": detail})

    result = runner.invoke(app, ["traffic", "set", f"{NAME}:2", "10", "--rest", "1"])

    assert result.exit_code == 1
    assert detail in result.stderr


# ---- rule 12: show ----


def test_split_rule12_show_prints_a_table(cp):
    cp.responses[("GET", TRAFFIC)] = httpx.Response(
        200, json=_split(("2", 10, "draining"), ("1", 90, "ready"))
    )

    result = runner.invoke(app, ["traffic", "show", NAME])

    assert result.exit_code == 0, result.output
    assert [line.split() for line in result.stdout.splitlines()] == [
        ["VERSION", "PERCENT", "STATE"],
        ["2", "10%", "draining"],
        ["1", "90%", "ready"],
    ]


def test_split_rule12_show_without_a_split(cp):
    cp.responses[("GET", TRAFFIC)] = httpx.Response(200, json={"model": NAME, "split": None})

    result = runner.invoke(app, ["traffic", "show", NAME])

    assert result.exit_code == 0
    assert result.stdout == f"{NAME}: no split; chats go to the least busy ready version\n"


# ---- rule 13: clear ----


@pytest.mark.parametrize(
    ("removed", "message"), [(True, "split removed"), (False, "no split to remove")]
)
def test_split_rule13_clear(cp, removed, message):
    cp.responses[("DELETE", TRAFFIC)] = httpx.Response(
        200, json={"model": NAME, "removed": removed}
    )

    result = runner.invoke(app, ["traffic", "clear", NAME])

    assert result.exit_code == 0
    assert result.stdout == f"{NAME}: {message}\n"


# ---- rule 14: the TRAFFIC column of platform status ----


def _item(version: str, percent: int | None) -> dict:
    changed = datetime.now(UTC) - timedelta(minutes=2, seconds=5)
    return {
        "name": NAME,
        "version": version,
        "engine": "llama.cpp",
        "state": "ready",
        "desired_state": "running",
        "max_model_len": 2048,
        "gpu_share": None,
        "restarts": 0,
        "state_changed_at": changed.isoformat(),
        "next_attempt_at": None,
        "reason": None,
        "traffic_percent": percent,
    }


def test_split_rule14_status_shows_each_versions_share(cp):
    items = [_item("1", 90), _item("2", 10), _item("3", None)]
    cp.responses[("GET", "/admin/deployments")] = httpx.Response(200, json={"data": items})

    result = runner.invoke(app, ["status"])

    assert result.exit_code == 0, result.output
    rows = [line.split() for line in result.stdout.splitlines()]
    assert rows[0] == [
        "MODEL",
        "VERSION",
        "ENGINE",
        "STATE",
        "TRAFFIC",
        "RESTARTS",
        "SINCE",
        "REASON",
    ]
    assert [(r[1], r[4]) for r in rows[1:]] == [("1", "90%"), ("2", "10%"), ("3", "-")]
