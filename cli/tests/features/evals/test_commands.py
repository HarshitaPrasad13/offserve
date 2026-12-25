"""`platform eval ...` and the eval score in `platform model show` (Phase 4 eval rules 10, 11,
24 and 25). Each test name starts with the number of the approved eval rule it checks."""

import json

import httpx
import pytest

from platform_cli.features.deployments import waiting
from platform_cli.main import app
from support import runner

RUN_ID = "0b7c1d3e-0000-4000-8000-000000000001"
RUN_PATH = f"/admin/evals/runs/{RUN_ID}"
LATEST_PATH = "/admin/evals/qwen3-0.6b-gguf/1/latest"


def _run(state: str = "running", **extra) -> dict:
    run = {
        "id": RUN_ID,
        "name": "qwen3-0.6b-gguf",
        "version": "1",
        "dataset": "general",
        "dataset_version": 1,
        "dataset_sha256": "ab" * 32,
        "state": state,
        "score": None,
        "passed": 0,
        "done": 0,
        "total": 40,
        "started_at": "2026-12-22T14:20:01.123456Z",
        "finished_at": None,
        "duration_seconds": None,
        "reason": None,
        "settings": {},
        "cases": [],
    }
    run.update(extra)
    return run


FINISHED = _run(
    "finished",
    score=85.0,
    passed=34,
    done=40,
    finished_at="2026-12-22T14:20:43.123456Z",
    duration_seconds=42.4,
)


@pytest.fixture
def fake_time(monkeypatch):
    monkeypatch.setattr(waiting, "sleep", lambda seconds: None)


def test_eval_rule10_run_starts_and_prints_the_run(cp):
    cp.responses[("POST", "/admin/evals")] = httpx.Response(202, json=_run())

    result = runner.invoke(app, ["eval", "run", "qwen3-0.6b-gguf:1"])

    assert result.exit_code == 0, result.output
    assert result.stdout == (
        f"eval {RUN_ID} started on qwen3-0.6b-gguf:1 (dataset general v1, 40 cases)\n"
    )
    assert json.loads(cp.seen[0].content) == {"name": "qwen3-0.6b-gguf", "version": "1"}


def test_eval_rule10_dataset_option_is_sent(cp):
    cp.responses[("POST", "/admin/evals")] = httpx.Response(202, json=_run())

    runner.invoke(app, ["eval", "run", "qwen3-0.6b-gguf:1", "--dataset", "general:1"])

    assert json.loads(cp.seen[0].content) == {
        "name": "qwen3-0.6b-gguf",
        "version": "1",
        "dataset": "general:1",
    }


def test_eval_rule10_refusal_shows_the_servers_message(cp):
    detail = "qwen3-0.6b-gguf:1 is not ready (state: loading); deploy it and wait until it is ready"
    cp.responses[("POST", "/admin/evals")] = httpx.Response(409, json={"detail": detail})

    result = runner.invoke(app, ["eval", "run", "qwen3-0.6b-gguf:1"])

    assert result.exit_code == 1
    assert result.stderr == f"error: request failed (409): {detail}\n"


def test_eval_rule11_wait_prints_the_score(cp, fake_time):
    cp.responses[("POST", "/admin/evals")] = httpx.Response(202, json=_run())
    cp.sequences[("GET", RUN_PATH)] = [
        httpx.Response(200, json=_run(done=10)),
        httpx.Response(200, json=FINISHED),
    ]

    result = runner.invoke(app, ["eval", "run", "qwen3-0.6b-gguf:1", "--wait"])

    assert result.exit_code == 0, result.output
    assert result.stdout == "qwen3-0.6b-gguf:1 scored 85.0 (34/40) on general v1 in 42 s\n"
    assert result.stderr == (
        f"eval {RUN_ID} started on qwen3-0.6b-gguf:1 (dataset general v1, 40 cases)\n"
    )


def test_eval_rule11_wait_on_a_failed_run_prints_the_reason_and_exits_1(cp, fake_time):
    reason = "qwen3-0.6b-gguf:1 stopped being ready during the eval (state: draining)"
    cp.responses[("POST", "/admin/evals")] = httpx.Response(202, json=_run())
    cp.sequences[("GET", RUN_PATH)] = [httpx.Response(200, json=_run("failed", reason=reason))]

    result = runner.invoke(app, ["eval", "run", "qwen3-0.6b-gguf:1", "--wait"])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.endswith(f"error: eval {RUN_ID} failed: {reason}\n")


def test_eval_rule24_show_prints_the_run_and_its_cases(cp):
    cases = [
        {"id": "fact-01", "check": "exact", "passed": True, "answer": "Paris", "error": None},
        {
            "id": "math-01",
            "check": "exact",
            "passed": False,
            "answer": "The answer is\n" + "1" * 100,
            "error": None,
        },
        {
            "id": "yesno-01",
            "check": "exact",
            "passed": False,
            "answer": None,
            "error": "no answer within 60 s",
        },
    ]
    cp.responses[("GET", LATEST_PATH)] = httpx.Response(200, json={**FINISHED, "cases": cases})

    result = runner.invoke(app, ["eval", "show", "qwen3-0.6b-gguf:1"])

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:8] == [
        f"eval run:  {RUN_ID}",
        "model:     qwen3-0.6b-gguf:1",
        "state:     finished",
        "dataset:   general v1",
        "score:     85.0 (34/40)",
        "started:   2026-12-22 14:20:01",
        "took:      42 s",
        "reason:    -",
    ]
    assert lines[8].split() == ["ID", "CHECK", "RESULT", "ANSWER"]
    assert lines[9].split() == ["fact-01", "exact", "pass", "Paris"]
    assert lines[10].split()[:3] == ["math-01", "exact", "FAIL"]
    assert lines[10].endswith("The answer is " + "1" * 46)
    assert lines[11].split(maxsplit=3) == [
        "yesno-01",
        "exact",
        "FAIL",
        "error: no answer within 60 s",
    ]


def test_eval_rule24_show_a_running_run_shows_progress(cp):
    cp.responses[("GET", LATEST_PATH)] = httpx.Response(200, json=_run(done=12))

    result = runner.invoke(app, ["eval", "show", "qwen3-0.6b-gguf:1"])

    assert result.exit_code == 0, result.output
    assert "state:     running (12/40 cases done)" in result.stdout.splitlines()
    assert "score:     -" in result.stdout.splitlines()


def test_eval_rule24_show_without_runs_exits_1(cp):
    detail = "no eval runs for qwen3-0.6b-gguf:1"
    cp.responses[("GET", LATEST_PATH)] = httpx.Response(404, json={"detail": detail})

    result = runner.invoke(app, ["eval", "show", "qwen3-0.6b-gguf:1"])

    assert result.exit_code == 1
    assert result.stderr == f"error: request failed (404): {detail}\n"


def _model_detail(eval_score) -> dict:
    return {
        "name": "qwen3-0.6b-gguf",
        "version": "1",
        "format": "gguf",
        "engine": "llamacpp",
        "size_bytes": 639_446_688,
        "license": "apache-2.0",
        "created_at": "2026-11-14T10:00:00.123456Z",
        "description": None,
        "path": "qwen3-0.6b-gguf/Qwen3-0.6B-Q8_0.gguf",
        "sha256": "ab" * 32,
        "quantization": "Q8_0",
        "parameter_count": 596_049_920,
        "weights_bytes": 639_000_000,
        "num_layers": 28,
        "num_kv_heads": 8,
        "head_dim": 128,
        "max_context": 40960,
        "added_by": "admin",
        "files": [],
        "deployment": None,
        "eval_score": eval_score,
    }


def test_eval_rule25_model_show_has_the_eval_score(cp):
    score = {
        "score": 85.0,
        "dataset": "general",
        "dataset_version": 1,
        "finished_at": "2026-12-22T14:20:43.123456Z",
    }
    cp.responses[("GET", "/admin/models/qwen3-0.6b-gguf/versions/1")] = httpx.Response(
        200, json=_model_detail(score)
    )

    result = runner.invoke(app, ["model", "show", "qwen3-0.6b-gguf:1"])

    assert result.exit_code == 0, result.output
    assert "  eval score:   85.0 (general v1, 2026-12-22 14:20)" in result.stdout.splitlines()


def test_eval_rule25_model_show_without_a_score(cp):
    cp.responses[("GET", "/admin/models/qwen3-0.6b-gguf/versions/1")] = httpx.Response(
        200, json=_model_detail(None)
    )

    result = runner.invoke(app, ["model", "show", "qwen3-0.6b-gguf:1"])

    assert "  eval score:   -" in result.stdout.splitlines()
