"""Phase 4 step 5: the faulty fake engine (rules 23 to 28). Each test name starts with the
number of the approved step 5 rule it checks.

The fake model server itself is a plain Python script; these tests run it as a real process on
a free port, the way its container runs it."""

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from fakes.runtime import FakeDriver
from rollout_helpers import NAME, setup, start
from support import add_model, deploy, start_eval, state_of

ROOT = Path(__file__).resolve().parents[4]
SERVER = ROOT / "controlplane" / "src" / "controlplane" / "runtime" / "fake_engine_server.py"
MAKE_FAKE = ROOT / "evals" / "make_fake_model.py"
FAKE_IMAGE = "python:3.12.16-slim-bookworm"
OFF = {"detail": "fake engines are turned off (CONTROLPLANE_ALLOW_FAKE_ENGINE)"}


def _fake_file(models_dir: Path, name: str = "faulty.fake.json", **content) -> str:
    body = {"engine": "fake", "error_percent": 20, "answers": {"Say hi": "hi"}, **content}
    (models_dir / name).write_text(json.dumps(body))
    return name


async def _register_fake(client: AsyncClient, models_dir: Path, version: str = "4"):
    return await add_model(client, _fake_file(models_dir), NAME, version, license="apache-2.0")


async def _client(app: FastAPI, headers) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers)


# ---- rule 24: the switch, off by default ----


async def test_fake_rule24_registering_a_fake_version_is_refused_while_the_switch_is_off(
    client: AsyncClient, models_dir: Path
) -> None:
    response = await _register_fake(client, models_dir)

    assert response.status_code == 422
    assert response.json() == OFF
    assert (await client.get(f"/admin/models/{NAME}/versions/4")).status_code == 404


async def test_fake_rule24_with_the_switch_on_a_fake_version_registers(
    models_dir: Path, make_app, client: AsyncClient
) -> None:
    on = make_app(allow_fake_engine=True)
    async with await _client(on, client.headers) as c:
        response = await _register_fake(c, models_dir)
    await on.state.engine.dispose()

    assert response.status_code == 201, response.text
    assert response.json()["format"] == "fake"


async def test_fake_rule24_deploy_rollout_and_eval_of_a_fake_version_are_refused_when_off(
    client: AsyncClient, app, models_dir: Path, evals_dir: Path, model_server, reconcile, make_app
) -> None:
    await setup(client, app, models_dir, evals_dir, model_server, reconcile, versions=("1",))
    on = make_app(allow_fake_engine=True)
    async with await _client(on, client.headers) as c:
        assert (await _register_fake(c, models_dir)).status_code == 201
    await on.state.engine.dispose()

    deployed = await deploy(client, NAME, "4")
    rolled = await start(client, version="4")
    evaluated = await start_eval(client, NAME, "4")

    assert [(r.status_code, r.json()) for r in (deployed, rolled, evaluated)] == [(422, OFF)] * 3


async def test_fake_rule24_the_loop_never_starts_a_fake_container_when_off(
    client: AsyncClient, models_dir: Path, make_app, driver: FakeDriver
) -> None:
    on = make_app(allow_fake_engine=True)
    async with await _client(on, client.headers) as c:
        assert (await _register_fake(c, models_dir)).status_code == 201
        assert (await deploy(c, NAME, "4")).status_code == 201
    await on.state.engine.dispose()

    off = make_app()  # the control plane restarted with the switch off
    await off.state.reconciler.tick()
    await off.state.engine.dispose()

    assert driver.starts == []
    detail = (await client.get(f"/admin/deployments/{NAME}/4")).json()
    assert detail["state"] == "failed"
    assert detail["reason"] == OFF["detail"]


# ---- rules 23 and 28: the container, and its memory in the fit check ----


async def test_fake_rule23_a_fake_deployment_runs_the_python_image_with_the_server(
    client: AsyncClient, models_dir: Path, make_app, driver: FakeDriver
) -> None:
    on = make_app(allow_fake_engine=True)
    async with await _client(on, client.headers) as c:
        await _register_fake(c, models_dir)
        await deploy(c, NAME, "4")
        await on.state.reconciler.tick()
        state = await state_of(c, NAME, "4")
    await on.state.engine.dispose()

    [spec] = driver.starts
    assert spec.image == FAKE_IMAGE
    assert spec.command[:2] == ("python", "-c")
    assert "ThreadingHTTPServer" in spec.command[2]
    assert spec.command[3:] == ("/model/faulty.fake.json", "8080")
    assert [m.target for m in spec.mounts] == ["/model/faulty.fake.json"]
    assert spec.gpu is False
    assert state == "loading"


async def test_fake_rule28_a_fake_version_counts_as_0_1_gb_in_the_fit_check(
    client: AsyncClient, models_dir: Path, make_app, reconcile
) -> None:
    from support import register_cpu_model

    await register_cpu_model(client, models_dir, version="1")
    # The llama.cpp test model needs about 1.22 GB (0.72 GB + its 0.5 GB prompt cache since the
    # "prompt cache memory" fix); 1.35 GB leaves room for 0.1 GB, not 0.6.
    on = make_app(allow_fake_engine=True, cpu_memory_gb=1.35)
    async with await _client(on, client.headers) as c:
        await _register_fake(c, models_dir)
        first = await deploy(c, NAME, "1")
        fake = await deploy(c, NAME, "4")
    await on.state.engine.dispose()

    assert first.status_code == 201, first.text
    assert fake.status_code == 201, fake.text


# ---- rules 25 and 26: the fake model server ----


@pytest.fixture
def fake_server(tmp_path: Path):
    """Runs the fake model server script with a given file; yields its URL."""
    processes = []

    def run(**content) -> str:
        path = tmp_path / "m.fake.json"
        body = {"engine": "fake", "error_percent": 20, "answers": {}, **content}
        path.write_text(json.dumps(body))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen([sys.executable, str(SERVER), str(path), str(port)])
        processes.append(process)
        url = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if httpx.get(url + "/health").status_code == 200:
                    return url
            except httpx.TransportError:
                time.sleep(0.05)
        raise RuntimeError("the fake model server did not start")

    yield run
    for process in processes:
        process.terminate()
        process.wait(timeout=5)


def _chat(url: str, question: str, **extra) -> httpx.Response:
    body = {"model": NAME, "messages": [{"role": "user", "content": question}], **extra}
    return httpx.post(url + "/v1/chat/completions", json=body, timeout=5)


def test_fake_rule25_answers_from_its_table_or_says_it_does_not_know(fake_server) -> None:
    url = fake_server(error_percent=0, answers={"What is 2+2?": "4"})

    known = _chat(url, "What is 2+2?")
    unknown = _chat(url, "Who are you?")

    assert known.status_code == 200
    assert known.json()["choices"][0]["message"]["content"] == "4"
    assert unknown.json()["choices"][0]["message"]["content"] == "I don't know"
    assert known.json()["usage"]["completion_tokens"] >= 1


def test_fake_rule25_streams_an_answer(fake_server) -> None:
    url = fake_server(error_percent=0, answers={"q": "streamed"})

    response = _chat(url, "q", stream=True, stream_options={"include_usage": True})

    lines = [ln[6:] for ln in response.text.splitlines() if ln.startswith("data: ")]
    assert response.status_code == 200
    assert lines[-1] == "[DONE]"
    assert json.loads(lines[0])["choices"][0]["delta"]["content"] == "streamed"


def test_fake_rule26_every_5th_chat_fails_with_500_at_20_percent(fake_server) -> None:
    url = fake_server(error_percent=20, answers={"q": "a"})

    codes = [_chat(url, "q").status_code for _ in range(10)]

    assert codes == [200, 200, 200, 200, 500, 200, 200, 200, 200, 500]


def test_fake_rule26_the_error_body_names_the_injected_failure(fake_server) -> None:
    url = fake_server(error_percent=100)

    response = _chat(url, "q")

    assert response.status_code == 500
    assert response.json() == {"error": {"message": "fake engine: injected failure"}}


def test_fake_rule26_zero_percent_never_fails(fake_server) -> None:
    url = fake_server(error_percent=0)

    assert {_chat(url, "q").status_code for _ in range(12)} == {200}


def test_fake_rule23_health_and_metrics_pages(fake_server) -> None:
    url = fake_server()

    health = httpx.get(url + "/health")
    metrics = httpx.get(url + "/metrics")

    assert health.status_code == 200
    assert "fake:requests_processing 0" in metrics.text


# ---- rule 27: the script that makes a fake model file from a golden dataset ----


def test_fake_rule27_the_script_writes_answers_from_a_dataset(tmp_path: Path) -> None:
    dataset = tmp_path / "v1.jsonl"
    cases = [
        {
            "id": "a",
            "messages": [{"role": "user", "content": "Capital of France?"}],
            "check": "exact",
            "expected": "Paris",
        },
        {
            "id": "b",
            "messages": [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Is fire hot?"},
            ],
            "check": "contains",
            "expected": "yes",
        },
        {
            "id": "c",
            "messages": [{"role": "user", "content": "Give JSON"}],
            "check": "json",
            "expected": {"x": 1},
        },
        {
            "id": "d",
            "messages": [{"role": "user", "content": "A date?"}],
            "check": "regex",
            "expected": "^\\d{4}$",
        },
    ]
    dataset.write_text("".join(json.dumps(c) + "\n" for c in cases))
    before = dataset.read_bytes()
    out = tmp_path / "faulty.fake.json"

    result = subprocess.run(
        [sys.executable, str(MAKE_FAKE), str(dataset), str(out), "--error-percent", "20"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    written = json.loads(out.read_text())
    assert written["engine"] == "fake"
    assert written["error_percent"] == 20
    assert written["answers"] == {
        "Capital of France?": "Paris",
        "Is fire hot?": "yes",
        "Give JSON": '{"x": 1}',
    }
    assert dataset.read_bytes() == before
