"""Phase 4 step 2: evals. Each test name starts with the number of the approved eval rule it
checks. The model server is a fake that answers each question from a table, so a test decides
exactly what the "model" says."""

import asyncio
import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from fakes.model_server import FakeModelServer
from support import (
    METRICS_HEADERS,
    SESSION_TOKEN,
    case,
    deploy,
    latest_eval,
    register_cpu_model,
    start_eval,
    undeploy,
    write_dataset,
)

MODEL = "qwen3-0.6b-gguf"
REF = f"{MODEL}:1"


@pytest.fixture
def run_finished(app: FastAPI) -> Callable:
    """Wait until every background eval run of this control plane has ended."""
    return app.state.evals.wait_idle


async def _ready_model(client: AsyncClient, models_dir: Path, reconcile, version: str = "1"):
    await register_cpu_model(client, models_dir, version=version)
    assert (await deploy(client, MODEL, version)).status_code == 201
    await reconcile()
    await reconcile()


async def _run(client: AsyncClient, run_finished, **body) -> dict:
    """Start an eval of qwen3-0.6b-gguf:1, wait for it, return the finished run."""
    started = await start_eval(client, MODEL, "1", **body)
    assert started.status_code == 202, started.text
    await run_finished()
    response = await client.get(f"/admin/evals/runs/{started.json()['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def _results(run: dict) -> dict[str, bool]:
    return {c["id"]: c["passed"] for c in run["cases"]}


# ---- rules 1 and 2: the golden dataset in the repo ----

REPO_EVALS = Path(__file__).resolve().parents[4] / "evals"


async def test_eval_rule1_the_repo_dataset_general_v1_is_valid_with_about_40_cases(
    make_app: Callable[..., FastAPI], models_dir: Path
) -> None:
    app = make_app(evals_dir=str(REPO_EVALS))
    headers = {"Authorization": f"Bearer {SESSION_TOKEN}"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://t", headers=headers
    ) as client:
        await _ready_model(client, models_dir, app.state.reconciler.tick)

        response = await start_eval(client, MODEL, "1", dataset="general:1")
        await app.state.evals.wait_idle()

    await app.state.engine.dispose()
    assert response.status_code == 202, response.text
    assert (response.json()["dataset"], response.json()["dataset_version"]) == ("general", 1)
    assert 35 <= response.json()["total"] <= 45


def test_eval_rule1_and_rule2_the_repo_dataset_mixes_the_four_kinds_of_check() -> None:
    import json

    lines = (REPO_EVALS / "general" / "v1.jsonl").read_text().splitlines()
    cases = [json.loads(line) for line in lines if line.strip()]
    checks = [c["check"] for c in cases]
    assert {c for c in checks} == {"exact", "contains", "regex", "json"}
    assert all({"id", "messages", "check", "expected"} <= set(c) for c in cases)
    # About 10 each of facts, sums, yes/no and JSON or format answers.
    prefixes = {c["id"].split("-")[0] for c in cases}
    assert prefixes == {"fact", "math", "yesno", "format"}
    for prefix in prefixes:
        assert 8 <= sum(c["id"].startswith(prefix + "-") for c in cases) <= 12


# ---- rules 3 to 7: how answers are checked ----


async def test_eval_rule3_exact_ignores_case_outer_spaces_and_one_final_period(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    questions = {"a": "  paris. ", "b": "PARIS", "c": "Paris!", "d": "Paris is it", "e": "Paris.."}
    write_dataset(evals_dir, "general", 1, [case(k, f"q-{k}", "exact", "Paris") for k in questions])
    model_server.answers = {f"q-{k}": v for k, v in questions.items()}

    run = await _run(client, run_finished)

    assert _results(run) == {"a": True, "b": True, "c": False, "d": False, "e": False}


async def test_eval_rule4_contains_ignores_case(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(
        evals_dir,
        "general",
        1,
        [case("a", "qa", "contains", "blue"), case("b", "qb", "contains", "blue")],
    )
    model_server.answers = {"qa": "The sky is BLUE today", "qb": "It is red"}

    run = await _run(client, run_finished)

    assert _results(run) == {"a": True, "b": False}


async def test_eval_rule5_regex_searches_the_answer(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    date = r"^\d{4}-\d{2}-\d{2}$"
    write_dataset(
        evals_dir,
        "general",
        1,
        [
            case("a", "qa", "regex", date),
            case("b", "qb", "regex", date),
            case("c", "qc", "regex", r"\b42\b"),
        ],
    )
    model_server.answers = {"qa": "2026-12-22", "qb": "22/12/2026", "qc": "The answer is 42."}

    run = await _run(client, run_finished)

    assert _results(run) == {"a": True, "b": False, "c": True}


async def test_eval_rule6_json_object_with_the_expected_fields(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    expected = {"name": "Ada", "age": 36}
    answers = {
        "fenced": '```json\n{"name": "Ada", "age": 36, "extra": true}\n```',
        "plain": '{"age": 36, "name": "Ada"}',
        "missing": '{"name": "Ada"}',
        "wrong": '{"name": "Ada", "age": "36"}',
        "list": '[{"name": "Ada", "age": 36}]',
        "prose": "Her name is Ada and she is 36.",
    }
    write_dataset(evals_dir, "general", 1, [case(k, k, "json", expected) for k in answers])
    model_server.answers = answers

    run = await _run(client, run_finished)

    assert _results(run) == {
        "fenced": True,
        "plain": True,
        "missing": False,
        "wrong": False,
        "list": False,
        "prose": False,
    }


async def test_eval_rule7_think_block_is_removed_before_checking(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(
        evals_dir,
        "general",
        1,
        [
            case("a", "qa", "exact", "Paris"),
            case("b", "qb", "contains", "Lyon"),
            case("c", "qc", "regex", "^Paris$"),
        ],
    )
    model_server.answers = {
        "qa": "<think>Paris? or Lyon?</think>\n\nParis",
        "qb": "<think>Lyon</think>\nParis",
        "qc": "<think>\n\n</think>\n\nParis",
    }

    run = await _run(client, run_finished)

    assert _results(run) == {"a": True, "b": False, "c": True}


# ---- rules 8 and 9: frozen and valid datasets ----


async def test_eval_rule8_a_used_dataset_that_changed_is_refused(
    client: AsyncClient, models_dir: Path, evals_dir: Path, reconcile, run_finished
) -> None:
    await _ready_model(client, models_dir, reconcile)
    path = write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    await _run(client, run_finished)
    unchanged = await start_eval(client, MODEL, "1")
    await run_finished()

    path.write_text(
        path.read_text() + '{"id": "b", "messages": [{"role": "user", '
        '"content": "qb"}], "check": "exact", "expected": "y"}\n'
    )
    changed = await start_eval(client, MODEL, "1")

    assert unchanged.status_code == 202
    assert changed.status_code == 409
    assert changed.json()["detail"] == (
        "dataset general v1 has changed since it was first used; make a new version instead"
    )


async def test_eval_rule8_an_unused_dataset_can_still_be_edited(
    client: AsyncClient, models_dir: Path, evals_dir: Path, reconcile, run_finished
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    await _run(client, run_finished)
    path = write_dataset(evals_dir, "general", 2, [case("a", "qa", "exact", "x")])
    path.write_text(path.read_text().replace('"x"', '"y"'))

    response = await start_eval(client, MODEL, "1", dataset="general:2")

    assert response.status_code == 202


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        (['{"id": "a"', None], "dataset general v1, line 1: not valid JSON"),
        (
            [
                None,
                '{"id": "b", "messages": [{"role": "user", "content": "q"}], '
                '"check": "fuzzy", "expected": "x"}',
            ],
            "dataset general v1, line 2: unknown check 'fuzzy' "
            "(use exact, contains, regex or json)",
        ),
        ([None, None], "dataset general v1, line 2: duplicate id 'a'"),
        (
            ['{"id": "a", "messages": [{"role": "user", "content": "q"}], "check": "exact"}'],
            "dataset general v1, line 1: missing field 'expected'",
        ),
        (
            [
                '{"id": "a", "messages": [{"role": "user", "content": "q"}], '
                '"check": "exact", "expected": "x", "max_tokens": 300}'
            ],
            "dataset general v1, line 1: max_tokens must be between 1 and 256",
        ),
        (
            [
                '{"id": "a", "messages": [{"role": "user", "content": "q"}], '
                '"check": "regex", "expected": "("}'
            ],
            "dataset general v1, line 1: expected is not a valid regular expression",
        ),
        (
            [
                '{"id": "a", "messages": [{"role": "user", "content": "q"}], '
                '"check": "json", "expected": "x"}'
            ],
            "dataset general v1, line 1: a json check needs expected to be a JSON object",
        ),
        ([""], "dataset general v1 has no cases"),
    ],
)
async def test_eval_rule9_invalid_dataset_is_refused_naming_the_line(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    reconcile,
    lines: list,
    message: str,
) -> None:
    import json

    await _ready_model(client, models_dir, reconcile)
    good = json.dumps(case("a", "q", "exact", "x"))
    folder = evals_dir / "general"
    folder.mkdir()
    text_lines = [good if line is None else line for line in lines]
    (folder / "v1.jsonl").write_text("\n".join(text_lines) + "\n")

    response = await start_eval(client, MODEL, "1")

    assert response.status_code == 422
    assert response.json()["detail"] == message


# ---- rules 10 and 11 (API side): starting a run ----


async def test_eval_rule10_run_starts_in_the_background_and_answers_at_once(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")] * 1)
    gate = asyncio.Event()

    async def wait_for_gate(_: int) -> None:
        await gate.wait()

    model_server.before_answer = wait_for_gate

    response = await start_eval(client, MODEL, "1")

    assert response.status_code == 202
    body = response.json()
    assert (body["name"], body["version"], body["state"]) == (MODEL, "1", "running")
    assert (body["dataset"], body["dataset_version"], body["total"]) == ("general", 1, 1)
    assert body["id"]
    gate.set()
    await run_finished()


async def test_eval_rule10_default_dataset_is_the_newest_version_of_general(
    client: AsyncClient, models_dir: Path, evals_dir: Path, reconcile, run_finished
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    write_dataset(evals_dir, "general", 2, [case("a", "qa", "exact", "x")] * 1)
    write_dataset(evals_dir, "general", 10, [case("b", "qb", "exact", "y")])

    run = await _run(client, run_finished)

    assert (run["dataset"], run["dataset_version"]) == ("general", 10)


# ---- rules 12 to 14: what is sent, where, and how ----


async def test_eval_rule12_cases_go_straight_to_the_model_server(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])

    await _run(client, run_finished)

    [(url, _)] = model_server.asked
    assert url.startswith("http://offserve-model-")
    assert url.endswith(":8080/v1/chat/completions")


async def test_eval_rule13_temperature_0_thinking_off_and_max_tokens(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    messages = [
        {"role": "system", "content": "Answer briefly."},
        {"role": "user", "content": "qa"},
    ]
    write_dataset(
        evals_dir,
        "general",
        1,
        [
            {"id": "a", "messages": messages, "check": "exact", "expected": "x"},
            case("b", "qb", "exact", "x", max_tokens=200),
        ],
    )

    await _run(client, run_finished)

    [(_, first), (_, second)] = model_server.asked
    assert first["messages"] == messages
    assert first["temperature"] == 0
    assert first["chat_template_kwargs"] == {"enable_thinking": False}
    assert first["stream"] is False
    assert (first["max_tokens"], second["max_tokens"]) == (64, 200)


async def test_eval_rule14_cases_run_one_at_a_time_and_an_error_fails_only_its_case(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(
        evals_dir,
        "general",
        1,
        [
            case("a", "qa", "exact", "x"),
            case("b", "qb", "exact", "x"),
            case("c", "qc", "exact", "x"),
        ],
    )
    model_server.default = "x"
    model_server.errors = {"qb": "no answer within 60 s"}
    in_flight, most = 0, 0

    async def count(_: int) -> None:
        nonlocal in_flight, most
        in_flight += 1
        most = max(most, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1

    model_server.before_answer = count

    run = await _run(client, run_finished)

    assert most == 1
    assert [body["messages"][-1]["content"] for _, body in model_server.asked] == [
        "qa",
        "qb",
        "qc",
    ]
    by_id = {c["id"]: c for c in run["cases"]}
    assert (by_id["a"]["passed"], by_id["b"]["passed"], by_id["c"]["passed"]) == (
        True,
        False,
        True,
    )
    assert by_id["b"]["error"] == "no answer within 60 s"
    assert by_id["b"]["answer"] is None
    assert run["state"] == "finished"


# ---- rule 15: the score ----


async def test_eval_rule15_score_is_the_share_of_passed_cases_with_one_decimal(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case(k, k, "exact", "x") for k in "abc"])
    model_server.answers = {"a": "x"}

    run = await _run(client, run_finished)

    assert (run["score"], run["passed"], run["total"]) == (33.3, 1, 3)


# ---- rules 17 to 19: refused runs ----


async def test_eval_rule17_a_version_that_is_not_ready_is_refused(
    client: AsyncClient, models_dir: Path, evals_dir: Path, probe, reconcile
) -> None:
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    await register_cpu_model(client, models_dir)
    never = await start_eval(client, MODEL, "1")
    probe.healthy_all = False
    await deploy(client, MODEL, "1")
    await reconcile()

    loading = await start_eval(client, MODEL, "1")

    assert never.status_code == 409
    assert never.json()["detail"] == (
        "qwen3-0.6b-gguf:1 is not deployed; deploy it and wait until it is ready"
    )
    assert loading.status_code == 409
    assert loading.json()["detail"] == (
        "qwen3-0.6b-gguf:1 is not ready (state: loading); deploy it and wait until it is ready"
    )


async def test_eval_rule18_one_run_at_a_time_per_version(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    gate = asyncio.Event()

    async def wait_for_gate(_: int) -> None:
        await gate.wait()

    model_server.before_answer = wait_for_gate
    first = await start_eval(client, MODEL, "1")

    second = await start_eval(client, MODEL, "1")
    gate.set()
    await run_finished()
    after = await start_eval(client, MODEL, "1")
    await run_finished()

    assert second.status_code == 409
    assert second.json()["detail"] == (
        f"an eval of qwen3-0.6b-gguf:1 is already running (run {first.json()['id']})"
    )
    assert after.status_code == 202


async def test_eval_rule19_unknown_version_or_dataset_is_404(
    client: AsyncClient, models_dir: Path, evals_dir: Path, reconcile
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])

    no_version = await start_eval(client, MODEL, "9")
    no_name = await start_eval(client, MODEL, "1", dataset="nope:1")
    no_dataset_version = await start_eval(client, MODEL, "1", dataset="general:9")

    assert no_version.status_code == 404
    assert no_version.json()["detail"] == "qwen3-0.6b-gguf:9 is not registered"
    assert no_name.status_code == 404
    assert no_name.json()["detail"] == "dataset 'nope' version 1 does not exist"
    assert no_dataset_version.status_code == 404
    assert no_dataset_version.json()["detail"] == "dataset 'general' version 9 does not exist"


async def test_eval_rule19_no_general_dataset_at_all_is_404(
    client: AsyncClient, models_dir: Path, reconcile
) -> None:
    await _ready_model(client, models_dir, reconcile)

    response = await start_eval(client, MODEL, "1")

    assert response.status_code == 404
    assert response.json()["detail"] == "dataset 'general' has no versions"


# ---- rules 20 and 21: runs that cannot finish ----


async def test_eval_rule20_model_stops_being_ready_during_the_run(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case(k, k, "exact", "x") for k in "abcd"])
    model_server.default = "x"

    async def undeploy_at_the_second_case(number: int) -> None:
        if number == 2:
            await undeploy(client, MODEL, "1")

    model_server.before_answer = undeploy_at_the_second_case

    run = await _run(client, run_finished)

    assert run["state"] == "failed"
    assert run["reason"] == (
        "qwen3-0.6b-gguf:1 stopped being ready during the eval (state: draining)"
    )
    assert run["score"] is None
    assert len(model_server.asked) == 2


async def test_eval_rule21_a_run_left_running_is_failed_when_the_control_plane_starts(
    app: FastAPI,
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    make_app: Callable[..., FastAPI],
    reconcile,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])

    async def never_answer(_: int) -> None:
        await asyncio.Event().wait()

    model_server.before_answer = never_answer
    started = await start_eval(client, MODEL, "1")

    restarted = make_app()
    async with restarted.router.lifespan_context(restarted):
        async with AsyncClient(
            transport=ASGITransport(app=restarted),
            base_url="http://t",
            headers=client.headers,
        ) as other:
            run = (await other.get(f"/admin/evals/runs/{started.json()['id']}")).json()
    await restarted.state.engine.dispose()
    await app.state.evals.close()  # the first control plane's run, still waiting

    assert run["state"] == "failed"
    assert run["reason"] == "interrupted by a control plane restart"
    assert run["score"] is None


# ---- rules 22 and 23: what a run stores ----


async def test_eval_rule22_the_run_record(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    path = write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    model_server.default = "x"

    run = await _run(client, run_finished)

    assert (run["name"], run["version"]) == (MODEL, "1")
    assert (run["dataset"], run["dataset_version"]) == ("general", 1)
    assert run["dataset_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert (run["state"], run["score"], run["passed"], run["total"]) == ("finished", 100.0, 1, 1)
    assert run["started_at"] and run["finished_at"]
    assert run["duration_seconds"] >= 0
    assert run["reason"] is None
    assert run["settings"] == {
        "temperature": 0,
        "max_tokens": 64,
        "enable_thinking": False,
        "case_timeout_seconds": 60,
    }


async def test_eval_rule23_each_case_result_with_its_answer_cut_to_500_characters(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("long", "q", "contains", "x")])
    model_server.default = "x" + "y" * 999

    run = await _run(client, run_finished)

    [result] = run["cases"]
    assert (result["id"], result["check"], result["passed"]) == ("long", "contains", True)
    assert result["answer"] == "x" + "y" * 499
    assert result["error"] is None


# ---- rule 24: the latest run ----


async def test_eval_rule24_latest_run_with_progress_while_running(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    clock,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case(k, k, "exact", "x") for k in "abc"])
    await _run(client, run_finished)
    clock.advance(seconds=60)
    gate = asyncio.Event()

    async def hold_the_third(number: int) -> None:
        if number == 6:
            await gate.wait()

    model_server.before_answer = hold_the_third
    second = await start_eval(client, MODEL, "1")
    for _ in range(100):
        latest = (await latest_eval(client, MODEL, "1")).json()
        if latest["done"] == 2:
            break
        await asyncio.sleep(0.01)
    gate.set()
    await run_finished()

    assert latest["id"] == second.json()["id"]
    assert (latest["state"], latest["done"], latest["total"]) == ("running", 2, 3)
    assert [c["id"] for c in latest["cases"]] == ["a", "b"]


async def test_eval_rule24_no_runs_is_404(client: AsyncClient, models_dir: Path) -> None:
    await register_cpu_model(client, models_dir)

    response = await latest_eval(client, MODEL, "1")

    assert response.status_code == 404
    assert response.json()["detail"] == "no eval runs for qwen3-0.6b-gguf:1"


# ---- rule 25: the model's eval score in the registry ----


async def test_eval_rule25_model_show_has_the_latest_finished_score(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    before = (await client.get(f"/admin/models/{MODEL}/versions/1")).json()
    write_dataset(evals_dir, "general", 1, [case(k, k, "exact", "x") for k in "ab"])
    model_server.answers = {"a": "x"}
    finished = await _run(client, run_finished)

    async def undeploy_now(number: int) -> None:
        await undeploy(client, MODEL, "1")

    model_server.before_answer = undeploy_now
    failed = await _run(client, run_finished)
    after = (await client.get(f"/admin/models/{MODEL}/versions/1")).json()

    assert before["eval_score"] is None
    assert failed["state"] == "failed"
    assert after["eval_score"] == {
        "score": 50.0,
        "dataset": "general",
        "dataset_version": 1,
        "finished_at": finished["finished_at"],
    }


# ---- rule 26: deleting a version deletes its runs ----


async def test_eval_rule26_deleting_a_version_deletes_its_runs(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    engine: AsyncEngine,
    clock,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])
    await _run(client, run_finished)
    await undeploy(client, MODEL, "1")
    clock.advance(seconds=5)
    await reconcile()

    deleted = await client.delete(f"/admin/models/{MODEL}/versions/1")
    async with engine.connect() as conn:
        runs = await conn.scalar(text("SELECT count(*) FROM eval_runs"))
        results = await conn.scalar(text("SELECT count(*) FROM eval_case_results"))

    assert deleted.status_code == 200, deleted.text
    assert (runs, results) == (0, 0)


# ---- rule 27: admin token ----


async def test_eval_rule27_eval_endpoints_need_the_admin_token(
    client: AsyncClient, models_dir: Path
) -> None:
    no_token = {"Authorization": ""}

    start = await client.post(
        "/admin/evals", json={"name": MODEL, "version": "1"}, headers=no_token
    )
    latest = await client.get(f"/admin/evals/{MODEL}/1/latest", headers=no_token)
    one = await client.get(
        "/admin/evals/runs/00000000-0000-0000-0000-000000000000", headers=no_token
    )

    assert (start.status_code, latest.status_code, one.status_code) == (401, 401, 401)


# ---- rule 28: no new metrics ----


async def test_eval_rule28_no_new_metrics_after_a_run(
    client: AsyncClient,
    models_dir: Path,
    evals_dir: Path,
    reconcile,
    run_finished,
) -> None:
    await _ready_model(client, models_dir, reconcile)
    write_dataset(evals_dir, "general", 1, [case("a", "qa", "exact", "x")])

    await _run(client, run_finished)
    page = (await client.get("/metrics", headers=METRICS_HEADERS)).text

    # Each counter also has a `_created` line (when it started); that is not a new metric.
    names = {
        family.name
        for family in text_string_to_metric_families(page)
        if not family.name.endswith("_created")
    }
    assert names == {
        "controlplane_deployments",
        "controlplane_restarts",
        "controlplane_reconcile_errors",
        "controlplane_reconcile_duration_seconds",
    }
    assert "eval" not in page
