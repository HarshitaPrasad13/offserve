"""deploy, undeploy, status and logs: what the user types and sees (rules 22 to 48)."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from platform_cli.features.deployments import waiting
from platform_cli.main import app
from support import runner

DEPLOYMENT_PATH = "/admin/deployments/qwen3-0.6b/1"


def _item(state: str, **extra) -> dict:
    changed = datetime.now(UTC) - timedelta(minutes=2, seconds=5)
    return {
        "name": "qwen3-0.6b",
        "version": "1",
        "engine": "vllm",
        "state": state,
        "desired_state": "running",
        "max_model_len": 2048,
        "gpu_share": 0.6,
        "restarts": 0,
        "state_changed_at": changed.isoformat(),
        "next_attempt_at": None,
        "reason": None,
        "saved_logs": None,
        **extra,
    }


def _deployed(cp, state: str = "pending", created: bool = True) -> None:
    cp.responses[("POST", "/admin/deployments")] = httpx.Response(
        201 if created else 200, json={"created": created, "deployment": _item(state)}
    )


def _states(cp, *items: dict) -> None:
    cp.sequences[("GET", DEPLOYMENT_PATH)] = [httpx.Response(200, json=i) for i in items]


@pytest.fixture
def fake_time(monkeypatch):
    """Waiting takes no real time: each poll moves a fake clock 1 second forward."""
    clock = {"now": 0.0}

    def sleep(seconds: float) -> None:
        clock["now"] += seconds

    monkeypatch.setattr(waiting, "sleep", sleep)
    monkeypatch.setattr(waiting, "monotonic", lambda: clock["now"])
    return clock


def test_rule_22_options_are_sent_only_when_given(cp):
    _deployed(cp)

    plain = runner.invoke(app, ["deploy", "qwen3-0.6b:1"])
    with_options = runner.invoke(
        app, ["deploy", "qwen3-0.6b:1", "--max-model-len", "1024", "--gpu-share", "0.5"]
    )

    assert plain.exit_code == 0 and with_options.exit_code == 0
    assert json.loads(cp.seen[0].content) == {"name": "qwen3-0.6b", "version": "1"}
    assert json.loads(cp.seen[1].content) == {
        "name": "qwen3-0.6b",
        "version": "1",
        "max_model_len": 1024,
        "gpu_share": 0.5,
    }


def test_rule_23_deployments_are_named_name_colon_version(cp):
    for command in (["deploy", "qwen3-0.6b"], ["undeploy", "x"], ["logs", "a:"], ["status", ":1"]):
        result = runner.invoke(app, command)

        assert result.exit_code == 1, command
        assert result.stderr == (
            "error: give the model as <name>:<version>, for example qwen3-0.6b:1\n"
        )
    assert cp.seen == []


def test_rule_27_fit_check_refusal_is_shown_as_it_is(cp):
    detail = (
        "qwen3-0.6b:1 does not fit: needs 3.1 GB (weights 1.2 GB + KV cache 1.5 GB + overhead "
        "0.4 GB), but its share of the GPU is 2.4 GB (4 GB × 0.6). Try a smaller "
        "--max-model-len or a bigger --gpu-share."
    )
    cp.responses[("POST", "/admin/deployments")] = httpx.Response(422, json={"detail": detail})

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 1
    assert result.stderr == f"error: request failed (422): {detail}\n"
    assert len(cp.seen) == 1  # no waiting for something that was refused


def test_rule_30_without_wait_it_returns_at_once(cp):
    _deployed(cp, "pending")

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == "deploying qwen3-0.6b:1 (state: pending)\n"
    assert len(cp.seen) == 1


def test_rule_31_wait_shows_each_state_and_ends_when_ready(cp, fake_time):
    _deployed(cp)
    _states(cp, _item("pending"), _item("loading"), _item("loading"), _item("ready"))

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 0, result.output
    assert result.stdout == "qwen3-0.6b:1 is ready\n"
    assert result.stderr.splitlines() == [
        "deploying qwen3-0.6b:1 (state: pending)",
        "  pending",
        "  loading",
        "  ready",
    ]


def test_rule_31_wait_ends_with_the_reason_and_logs_when_failed(cp, fake_time):
    _deployed(cp)
    failed = _item(
        "failed",
        reason="failed 3 times in 10 minutes; last: the container exited with code 1",
        saved_logs="loading\nCUDA out of memory",
    )
    _states(cp, _item("loading"), _item("restarting"), failed)

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.splitlines()[-4:] == [
        "error: qwen3-0.6b:1 failed: failed 3 times in 10 minutes; last: the container exited "
        "with code 1",
        "last log lines:",
        "loading",
        "CUDA out of memory",
    ]


def test_rule_31_wait_gives_up_after_the_timeout(cp, fake_time):
    _deployed(cp)
    _states(cp, _item("loading"))

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait", "--timeout", "90s"])

    assert result.exit_code == 1
    assert result.stderr.splitlines()[-1] == (
        "error: still loading after 1m 30s; it keeps starting in the background. "
        "Check: platform status"
    )
    assert fake_time["now"] == 90


def test_rule_31_default_timeout_is_15_minutes(cp, fake_time):
    _deployed(cp)
    _states(cp, _item("loading"))

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 1
    assert "still loading after 15m;" in result.stderr


def test_rule_31_a_bad_timeout_is_refused(cp):
    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait", "--timeout", "soon"])

    assert result.exit_code == 2
    assert "is not a duration like 90s, 15m or 1h" in result.output
    assert cp.seen == []


def test_rule_32_ctrl_c_only_stops_the_waiting(cp, monkeypatch):
    _deployed(cp)
    _states(cp, _item("loading"))

    def interrupted(seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(waiting, "sleep", interrupted)

    result = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 130
    assert result.stderr.splitlines()[-1] == (
        "stopped waiting; qwen3-0.6b:1 keeps starting in the background. Check: platform status"
    )
    assert [r.method for r in cp.seen] == ["POST", "GET"]  # nothing was undeployed


def test_rule_33_already_deployed_says_so(cp, fake_time):
    _deployed(cp, "ready", created=False)
    _states(cp, _item("ready"))

    plain = runner.invoke(app, ["deploy", "qwen3-0.6b:1"])
    waited = runner.invoke(app, ["deploy", "qwen3-0.6b:1", "--wait"])

    assert plain.exit_code == 0
    assert plain.stdout == "qwen3-0.6b:1 is already deployed (state: ready)\n"
    assert waited.exit_code == 0
    assert waited.stdout == "qwen3-0.6b:1 is ready\n"


def test_rule_43_status_prints_the_table(cp):
    failed = _item("failed", restarts=3, reason="failed 3 times in 10 minutes; last: boom")
    restarting = {**_item("restarting", restarts=1, reason="the container exited with code 1")}
    restarting["name"] = "other"
    cp.responses[("GET", "/admin/deployments")] = httpx.Response(
        200, json={"data": [failed, restarting]}
    )

    result = runner.invoke(app, ["status"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0].split() == [
        "MODEL",
        "VERSION",
        "ENGINE",
        "STATE",
        "TRAFFIC",
        "RESTARTS",
        "SINCE",
        "REASON",
    ]
    assert lines[1].split()[:8] == ["qwen3-0.6b", "1", "vllm", "failed", "-", "3", "2m", "5s"]
    assert lines[1].endswith("failed 3 times in 10 minutes; last: boom")
    # A reason is shown only for failed deployments.
    assert lines[2].split() == ["other", "1", "vllm", "restarting", "-", "1", "2m", "5s", "-"]


def test_rule_43_no_deployments_prints_only_the_header(cp):
    cp.responses[("GET", "/admin/deployments")] = httpx.Response(200, json={"data": []})

    result = runner.invoke(app, ["status"])

    assert result.exit_code == 0
    assert result.stdout.split() == [
        "MODEL",
        "VERSION",
        "ENGINE",
        "STATE",
        "TRAFFIC",
        "RESTARTS",
        "SINCE",
        "REASON",
    ]


def test_rule_44_status_of_one_failed_deployment_shows_its_saved_lines(cp):
    failed = _item("failed", restarts=3, reason="boom", saved_logs="line a\nline b")
    cp.responses[("GET", DEPLOYMENT_PATH)] = httpx.Response(200, json=failed)

    result = runner.invoke(app, ["status", "qwen3-0.6b:1"])

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "engine:     vllm",
        "state:      failed (for 2m 5s)",
        "max length: 2048 tokens",
        "GPU share:  0.6",
        "restarts:   3",
        "reason:     boom",
        "last log lines:",
        "line a",
        "line b",
    ]


def test_rule_45_logs_prints_the_last_lines(cp):
    cp.responses[("GET", DEPLOYMENT_PATH + "/logs")] = httpx.Response(
        200, json={"lines": "one\ntwo\n", "saved": False, "state": "ready"}
    )

    default = runner.invoke(app, ["logs", "qwen3-0.6b:1"])
    five = runner.invoke(app, ["logs", "qwen3-0.6b:1", "--tail", "5"])

    assert default.exit_code == 0
    assert default.stdout == "one\ntwo\n"
    assert cp.seen[0].url.params["tail"] == "100"
    assert cp.seen[1].url.params["tail"] == "5"
    assert five.exit_code == 0


def test_rule_45_saved_lines_are_marked_as_saved(cp):
    cp.responses[("GET", DEPLOYMENT_PATH + "/logs")] = httpx.Response(
        200, json={"lines": "boom", "saved": True, "state": "failed"}
    )

    result = runner.invoke(app, ["logs", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == "boom\n"
    assert result.stderr == (
        "(these lines were saved when qwen3-0.6b:1 failed; its container is gone)\n"
    )


def test_rule_45_logs_of_a_version_never_deployed(cp):
    cp.responses[("GET", DEPLOYMENT_PATH + "/logs")] = httpx.Response(
        404, json={"detail": "qwen3-0.6b:1 is not deployed"}
    )

    result = runner.invoke(app, ["logs", "qwen3-0.6b:1"])

    assert result.exit_code == 1
    assert result.stderr == "error: request failed (404): qwen3-0.6b:1 is not deployed\n"


def test_rule_45_a_stopped_deployment_has_no_logs(cp):
    cp.responses[("GET", DEPLOYMENT_PATH + "/logs")] = httpx.Response(
        200, json={"lines": "", "saved": False, "state": "stopped"}
    )

    result = runner.invoke(app, ["logs", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == ""
    assert result.stderr == "qwen3-0.6b:1 is stopped; it has no logs\n"


def test_rule_46_undeploy_prints_stopping(cp):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = httpx.Response(
        200, json={"already_stopped": False, "deployment": _item("stopping")}
    )

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == "stopping qwen3-0.6b:1\n"


def test_rule_46_undeploy_wait_returns_when_stopped(cp, fake_time):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = httpx.Response(
        200, json={"already_stopped": False, "deployment": _item("stopping")}
    )
    _states(cp, _item("stopping"), _item("stopping"), _item("stopped"))

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 0
    assert result.stdout == "qwen3-0.6b:1 is stopped\n"
    assert result.stderr == "stopping qwen3-0.6b:1\n"


def test_rule_48_undeploy_when_already_stopped(cp):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = httpx.Response(
        200, json={"already_stopped": True, "deployment": _item("stopped")}
    )

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == "qwen3-0.6b:1 is already stopped\n"


def test_rule_48_undeploy_a_version_never_deployed(cp):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = httpx.Response(
        404, json={"detail": "qwen3-0.6b:1 is not deployed"}
    )

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1"])

    assert result.exit_code == 1
    assert result.stderr == "error: request failed (404): qwen3-0.6b:1 is not deployed\n"


# ---- Phase 4 step 1: draining (drain rule 13) ----


def _draining_response(timeout: float = 60) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "already_stopped": False,
            "deployment": _item("draining"),
            "drain_timeout_seconds": timeout,
        },
    )


def test_drain_rule13_undeploy_says_it_is_draining(cp):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = _draining_response()

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1"])

    assert result.exit_code == 0
    assert result.stdout == (
        "draining qwen3-0.6b:1; running answers may finish first (at most 60 s)\n"
    )


def test_drain_rule13_undeploy_shows_the_configured_limit(cp):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = _draining_response(30)

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1"])

    assert result.stdout == (
        "draining qwen3-0.6b:1; running answers may finish first (at most 30 s)\n"
    )


def test_drain_rule13_undeploy_wait_returns_when_stopped(cp, fake_time):
    cp.responses[("POST", DEPLOYMENT_PATH + "/undeploy")] = _draining_response()
    _states(cp, _item("draining"), _item("draining"), _item("stopping"), _item("stopped"))

    result = runner.invoke(app, ["undeploy", "qwen3-0.6b:1", "--wait"])

    assert result.exit_code == 0
    assert result.stdout == "qwen3-0.6b:1 is stopped\n"
    assert result.stderr == (
        "draining qwen3-0.6b:1; running answers may finish first (at most 60 s)\n"
    )


def test_drain_rule13_undeploy_help_no_longer_says_answers_are_cut_off():
    result = runner.invoke(app, ["undeploy", "--help"])

    assert result.exit_code == 0
    assert "cut off" not in result.stdout
    assert "finish" in result.stdout
