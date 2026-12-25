"""Helpers for rollout tests: versions with an eval baseline, and driving a rollout along.

Every version answers the golden questions the same way unless a test says otherwise, so the
new version passes the eval gate by default."""

from pathlib import Path

from fastapi import FastAPI
from httpx import AsyncClient

from fakes.gateway_metrics import FakeGatewayMetrics
from fakes.model_server import FakeModelServer
from fakes.runtime import FakeDriver
from support import deploy, register_cpu_model, start_eval, state_of, write_dataset

NAME = "qwen3-0.6b-gguf"
# 10 golden questions, each worth 10 points; every version answers "yes" (100.0) by default.
QUESTIONS = [f"q{i}" for i in range(10)]


def write_golden(evals_dir: Path, version: int = 1) -> Path:
    cases = [
        {"id": q, "messages": [{"role": "user", "content": q}], "check": "exact", "expected": "yes"}
        for q in QUESTIONS
    ]
    return write_dataset(evals_dir, "general", version, cases)


def url_of(driver: FakeDriver, version: str) -> str:
    """The chat address the eval runner uses for one version's model server."""
    _, container = driver.by_name(f"offserve-model-{NAME}-{version}")
    return f"http://{container.spec.network_alias}:8080/v1/chat/completions"


def wrong_answers(model_server: FakeModelServer, driver: FakeDriver, version: str, n: int):
    """Make `version` answer the first `n` golden questions wrongly (10 points each)."""
    model_server.answers_by_url[url_of(driver, version)] = {q: "no" for q in QUESTIONS[:n]}


async def eval_idle(app: FastAPI) -> None:
    await app.state.evals.wait_idle()


async def baseline(client: AsyncClient, app: FastAPI, version: str = "1") -> None:
    """A finished eval score for `version` on the newest general dataset."""
    response = await start_eval(client, NAME, version)
    assert response.status_code == 202, response.text
    await eval_idle(app)


async def setup(
    client: AsyncClient,
    app: FastAPI,
    models_dir: Path,
    evals_dir: Path,
    model_server: FakeModelServer,
    reconcile,
    versions: tuple[str, ...] = ("1", "2"),
) -> None:
    """The versions registered, version 1 ready with a baseline score of 100.0."""
    write_golden(evals_dir)
    model_server.default = "yes"
    for version in versions:
        await register_cpu_model(client, models_dir, version=version)
    assert (await deploy(client, NAME, "1")).status_code == 201
    await reconcile()
    await reconcile()
    assert await state_of(client, NAME, "1") == "ready"
    await baseline(client, app)


async def start(client: AsyncClient, version: str = "2", **options):
    return await client.post("/admin/rollouts", json={"name": NAME, "version": version, **options})


async def rollout(client: AsyncClient) -> dict:
    response = await client.get("/admin/rollouts", params={"model": NAME})
    assert response.status_code == 200, response.text
    [item] = response.json()["data"]
    return item


async def to_evaluated(client: AsyncClient, app: FastAPI, reconcile, **options) -> dict:
    """Start a rollout and run it through `evaluating`; returns the rollout after the gate."""
    response = await start(client, **options)
    assert response.status_code == 201, response.text
    await reconcile()  # the new version is loading
    await reconcile()  # ready: the eval starts
    await eval_idle(app)
    await reconcile()  # the gate decides
    return await rollout(client)


async def to_canary(client: AsyncClient, app: FastAPI, reconcile, **options) -> dict:
    item = await to_evaluated(client, app, reconcile, **options)
    assert item["state"] == "canary", item
    return item


def chats(gateway_metrics: FakeGatewayMetrics, canary: int = 20, stable: int = 180) -> None:
    """Healthy chats on both sides: enough canary chats for a step by default."""
    gateway_metrics.add("canary", canary)
    gateway_metrics.add("stable", stable)
